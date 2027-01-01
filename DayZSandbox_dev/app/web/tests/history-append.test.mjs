import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';

const here = path.dirname(fileURLToPath(import.meta.url));
const coeditPath = path.resolve(here, '..', 'src', 'coedit.ts');
const coeditSource = readFileSync(coeditPath, 'utf8');

const BASELINE_SOURCE = `function mergeBatches(recs: BatchRecord[]): void {
  if (recs.length === 0) return;
  set((prev) => {
    const byId = new Map(prev.batches.map((b) => [b.batch, b]));
    for (const r of recs) {
      if (r && typeof r.batch === 'string' && typeof r.rev === 'number') byId.set(r.batch, r);
    }
    const batches = [...byId.values()].sort((a, b) => a.rev - b.rev);
    return { batches };
  });
}`;

function extractMergeBatchesSource(sourceText) {
  const sourceFile = ts.createSourceFile('coedit.ts', sourceText, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
  let found = null;
  const visit = (node) => {
    if (found) return;
    if (ts.isFunctionDeclaration(node) && node.name && node.name.text === 'mergeBatches') {
      found = sourceText.slice(node.getStart(sourceFile), node.end);
      return;
    }
    ts.forEachChild(node, visit);
  };
  visit(sourceFile);
  if (!found) throw new Error('mergeBatches not found in src/coedit.ts');
  return found;
}

function transpile(source) {
  return ts.transpileModule(source, {
    compilerOptions: {
      target: ts.ScriptTarget.ES2020,
      module: ts.ModuleKind.None,
    },
  }).outputText;
}

function createRunner(source, InjectedMap = Map) {
  const js = transpile(source);
  let state;
  let setCalls = 0;
  const set = (updater) => {
    setCalls += 1;
    state = typeof updater === 'function' ? updater(state) : updater;
  };
  const mergeBatches = new Function('set', 'Map', `${js}
return mergeBatches;`)(set, InjectedMap);
  return {
    run(prev, recs) {
      state = prev;
      setCalls = 0;
      mergeBatches(recs);
      return { state, setCalls };
    },
  };
}

function makeMapTracker() {
  let constructed = 0;
  class InjectedMap extends Map {
    constructor(...args) {
      super(...args);
      constructed += 1;
    }
  }
  return {
    Map: InjectedMap,
    count: () => constructed,
    reset: () => {
      constructed = 0;
    },
  };
}

function snapshotPrevious(prev) {
  const batchesRef = prev.batches;
  const elements = prev.batches.slice();
  const fields = prev.batches.map((b) => (b && typeof b === 'object' ? { ...b } : b));
  return { state: prev, batchesRef, elements, fields };
}

function assertPreviousUnchanged(prev, snap, label) {
  assert.equal(prev, snap.state, `${label}: previous state identity changed`);
  assert.equal(prev.batches, snap.batchesRef, `${label}: previous batches array identity changed`);
  assert.equal(prev.batches.length, snap.elements.length, `${label}: previous batches length changed`);
  for (let i = 0; i < snap.elements.length; i += 1) {
    const current = prev.batches[i];
    assert.equal(current, snap.elements[i], `${label}: previous element ${i} identity changed`);
    if (current && typeof current === 'object') {
      assert.deepEqual(current, snap.fields[i], `${label}: previous element ${i} mutated`);
    } else {
      assert.equal(current, snap.fields[i], `${label}: previous element ${i} mutated`);
    }
  }
}

const actualSource = extractMergeBatchesSource(coeditSource);
const baselineMap = makeMapTracker();
const candidateMap = makeMapTracker();
const baselineRunner = createRunner(BASELINE_SOURCE, baselineMap.Map);
const candidateRunner = createRunner(actualSource, candidateMap.Map);

function assertParity(prev, recs, label) {
  const snap = snapshotPrevious(prev);
  baselineMap.reset();
  candidateMap.reset();
  const baseline = baselineRunner.run(prev, recs);
  const baselineMaps = baselineMap.count();
  assertPreviousUnchanged(prev, snap, `${label} baseline`);
  const candidate = candidateRunner.run(prev, recs);
  const candidateMaps = candidateMap.count();
  assertPreviousUnchanged(prev, snap, `${label} candidate`);
  assert.equal(candidate.setCalls, baseline.setCalls, `${label}: set call count`);
  assert.ok(baseline.state, `${label}: baseline state missing`);
  assert.ok(candidate.state, `${label}: candidate state missing`);
  const baselineBatches = baseline.state.batches;
  const candidateBatches = candidate.state.batches;
  assert.equal(candidateBatches.length, baselineBatches.length, `${label}: result length`);
  for (let i = 0; i < baselineBatches.length; i += 1) {
    assert.equal(candidateBatches[i], baselineBatches[i], `${label}: result element ${i} identity or order mismatch`);
  }
  assert.deepEqual(candidate.state, baseline.state, `${label}: result state mismatch`);
  return { baselineMaps, candidateMaps, baseline, candidate };
}

function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function makeSortedUniqueState(rand, maxLen = 24, minLen = 0) {
  const span = maxLen - minLen + 1;
  const len = minLen + Math.floor(rand() * span);
  const batches = [];
  const used = new Set();
  let rev = Math.floor(rand() * 21) - 10;
  for (let i = 0; i < len; i += 1) {
    if (i > 0) rev += Math.floor(rand() * 4);
    let batch;
    do {
      batch = `b${i}-${Math.floor(rand() * 0x100000000).toString(36)}`;
    } while (used.has(batch));
    used.add(batch);
    batches.push({ batch, rev, payload: i });
  }
  return { batches };
}

function makeRecord(batch, rev, payload) {
  return payload === undefined ? { batch, rev } : { batch, rev, payload };
}

{
  const empty = { batches: [] };
  const first = makeRecord('first', -5, 'first');
  const result = assertParity(empty, [first], 'empty fast append');
  assert.equal(result.baselineMaps, 1);
  assert.equal(result.candidateMaps, 0);
}

{
  const a = makeRecord('a', 1, 'a');
  const b = makeRecord('b', 2, 'b');
  const prev = { batches: [a, b] };
  const r = makeRecord('r', 3, 'r');
  const result = assertParity(prev, [r], 'fast append');
  assert.equal(result.baselineMaps, 1, 'baseline should construct Map in fast append case');
  assert.equal(result.candidateMaps, 0, 'candidate should avoid Map in fast append case');
  assert.notEqual(result.candidate.state.batches, prev.batches, 'fast append should return a new array');
  assert.equal(result.candidate.state.batches[0], a, 'fast append keeps first reference');
  assert.equal(result.candidate.state.batches[1], b, 'fast append keeps second reference');
  assert.equal(result.candidate.state.batches[2], r, 'fast append adds exact new record reference');
}

{
  const a = makeRecord('a', 1, 'a');
  const b = makeRecord('b', 5, 'b');
  const duplicate = makeRecord('a', 9, 'dup');
  const prev = { batches: [a, b] };
  const result = assertParity(prev, [duplicate], 'duplicate fallback');
  assert.equal(result.baselineMaps, 1);
  assert.equal(result.candidateMaps, 1, 'duplicate should use fallback Map');
}

{
  const prev = { batches: [makeRecord('a', 1), makeRecord('b', 5)] };
  const result = assertParity(prev, [makeRecord('c', 5)], 'equal rev fallback');
  assert.equal(result.candidateMaps, 1, 'equal revision should use fallback Map');
}

{
  const prev = { batches: [makeRecord('a', 1), makeRecord('b', 5)] };
  const result = assertParity(prev, [makeRecord('c', 0)], 'older rev fallback');
  assert.equal(result.candidateMaps, 1, 'older revision should use fallback Map');
}

{
  const prev = { batches: [makeRecord('a', 1), makeRecord('b', 2)] };
  const result = assertParity(prev, [makeRecord('c', 6), makeRecord('d', 0)], 'multi record fallback');
  assert.equal(result.candidateMaps, 1, 'multiple records should use fallback Map');
}

for (const invalid of [null, undefined, { batch: 7, rev: 5 }, { batch: 'str', rev: '5' }, {}]) {
  const prev = { batches: [makeRecord('a', 1), makeRecord('b', 2)] };
  const result = assertParity(prev, [invalid], 'invalid record fallback');
  assert.equal(result.candidateMaps, 1, 'invalid record should use fallback Map');
}

for (const rev of [NaN, Infinity, -Infinity]) {
  const prev = { batches: [makeRecord('a', 1), makeRecord('b', 2)] };
  const result = assertParity(prev, [makeRecord('nf', rev)], 'nonfinite new rev fallback');
  assert.equal(result.candidateMaps, 1, 'nonfinite new revision should use fallback Map');
}

{
  const prev = { batches: [makeRecord('x', Infinity), makeRecord('y', 2)] };
  const result = assertParity(prev, [makeRecord('z', 3)], 'nonfinite previous fallback');
  assert.equal(result.candidateMaps, 1, 'nonfinite previous revision should use fallback Map');
}

{
  const prev = { batches: [makeRecord('x', 1), makeRecord('y', NaN)] };
  const result = assertParity(prev, [makeRecord('z', 2)], 'nonfinite previous tail fallback');
  assert.equal(result.candidateMaps, 1, 'nonfinite previous tail should use fallback Map');
}

{
  const prev = { batches: [makeRecord('a', 1)] };
  const result = assertParity(prev, [], 'empty recs');
  assert.equal(result.baselineMaps, 0);
  assert.equal(result.candidateMaps, 0);
}

const fastRand = mulberry32(0xc0ffee);
for (let i = 0; i < 60; i += 1) {
  const prev = makeSortedUniqueState(fastRand, 24, 0);
  const lastRev = prev.batches.length === 0 ? -100 : prev.batches[prev.batches.length - 1].rev;
  const r = makeRecord(`fast-${i}-${Math.floor(fastRand() * 1e9)}`, lastRev + 1 + Math.floor(fastRand() * 7), i);
  const label = `random fast ${i}`;
  const result = assertParity(prev, [r], label);
  assert.equal(result.baselineMaps, 1, `${label}: baseline Map`);
  assert.equal(result.candidateMaps, 0, `${label}: candidate should avoid Map`);
}

const mixedRand = mulberry32(0x5eed1234);
for (let i = 0; i < 90; i += 1) {
  const mode = i % 9;
  const label = `mixed ${i} mode ${mode}`;
  let prev;
  let recs;
  let expectCandidateMaps;

  if (mode === 0) {
    prev = makeSortedUniqueState(mixedRand, 22, 0);
    const lastRev = prev.batches.length === 0 ? -100 : prev.batches[prev.batches.length - 1].rev;
    recs = [makeRecord(`mix-fast-${i}`, lastRev + 1 + Math.floor(mixedRand() * 5), 'fast')];
    expectCandidateMaps = 0;
  } else if (mode === 1) {
    prev = makeSortedUniqueState(mixedRand, 22, 1);
    const old = prev.batches[Math.floor(mixedRand() * prev.batches.length)];
    const lastRev = prev.batches[prev.batches.length - 1].rev;
    recs = [makeRecord(old.batch, lastRev + 1 + Math.floor(mixedRand() * 5), 'dup')];
    expectCandidateMaps = 1;
  } else if (mode === 2) {
    prev = makeSortedUniqueState(mixedRand, 22, 1);
    const lastRev = prev.batches[prev.batches.length - 1].rev;
    recs = [makeRecord(`mix-equal-${i}`, lastRev, 'equal')];
    expectCandidateMaps = 1;
  } else if (mode === 3) {
    prev = makeSortedUniqueState(mixedRand, 22, 1);
    const lastRev = prev.batches[prev.batches.length - 1].rev;
    recs = [makeRecord(`mix-older-${i}`, lastRev - 1 - Math.floor(mixedRand() * 5), 'older')];
    expectCandidateMaps = 1;
  } else if (mode === 4) {
    prev = makeSortedUniqueState(mixedRand, 22, 0);
    const count = 2 + Math.floor(mixedRand() * 3);
    recs = [];
    for (let j = 0; j < count; j += 1) {
      recs.push(makeRecord(`mix-multi-${i}-${j}`, Math.floor(mixedRand() * 41) - 20, j));
    }
    if (mixedRand() < 0.5) {
      recs[1] = makeRecord(recs[0].batch, recs[1].rev, 'multi-dup');
    }
    if (mixedRand() < 0.3) recs.push(null);
    expectCandidateMaps = 1;
  } else if (mode === 5) {
    prev = makeSortedUniqueState(mixedRand, 22, 0);
    const invalidChoices = [null, undefined, { batch: 123, rev: 5 }, { batch: 'bad-rev', rev: '5' }, {}];
    recs = [invalidChoices[i % invalidChoices.length]];
    expectCandidateMaps = 1;
  } else if (mode === 6) {
    prev = makeSortedUniqueState(mixedRand, 22, 0);
    const rev = [NaN, Infinity, -Infinity][i % 3];
    recs = [makeRecord(`mix-nf-${i}`, rev, 'nf')];
    expectCandidateMaps = 1;
  } else if (mode === 7) {
    prev = makeSortedUniqueState(mixedRand, 22, 2);
    const index = Math.floor(mixedRand() * prev.batches.length);
    prev.batches[index].rev = [NaN, Infinity, -Infinity][i % 3];
    let maxFinite = -Infinity;
    for (const b of prev.batches) {
      if (Number.isFinite(b.rev) && b.rev > maxFinite) maxFinite = b.rev;
    }
    recs = [makeRecord(`mix-prev-nf-${i}`, Number.isFinite(maxFinite) ? maxFinite + 1 : 0, 'prev-nf')];
    expectCandidateMaps = 1;
  } else {
    prev = makeSortedUniqueState(mixedRand, 22, 1);
    const old = prev.batches[Math.floor(mixedRand() * prev.batches.length)];
    recs = [makeRecord(old.batch, old.rev - 1 - Math.floor(mixedRand() * 5), 'dup-older')];
    expectCandidateMaps = 1;
  }

  const result = assertParity(prev, recs, label);
  assert.equal(result.baselineMaps, 1, `${label}: baseline should construct Map`);
  if (expectCandidateMaps === 0) {
    assert.equal(result.candidateMaps, 0, `${label}: expected fast append without Map`);
  } else {
    assert.equal(result.candidateMaps, 1, `${label}: expected fallback Map construction`);
  }
}

console.log('history-append.test.mjs passed');
