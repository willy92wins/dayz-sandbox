import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import test from 'node:test';
import vm from 'node:vm';

const require = createRequire(import.meta.url);
const ts = require('typescript');

const candidates = [
  new URL('./store.ts', import.meta.url),
  new URL('../src/store.ts', import.meta.url),
  new URL('../src/lib/store.ts', import.meta.url),
  new URL('../src/state/store.ts', import.meta.url),
  new URL('../src/stores/store.ts', import.meta.url),
  new URL('../src/lib/stores/store.ts', import.meta.url),
  new URL('../src/app/store.ts', import.meta.url),
];
const storeUrl = candidates.find((url) => existsSync(url));
assert.ok(storeUrl, `store.ts not found; looked at: ${candidates.join(', ')}`);
const source = readFileSync(storeUrl, 'utf8');

const sourceStart = source.indexOf('let dockApiRef: DockviewApi | null = null;');
const sourceEnd = source.indexOf('export function scheduleProfileSave(', sourceStart);
assert.ok(sourceStart >= 0 && sourceEnd > sourceStart, 'layout guard and functions not found');

const presetStart = source.indexOf('export function resetCurrentModeLayoutToFactory(', sourceEnd);
const presetEnd = source.indexOf('export function updateShortcutBinding(', presetStart);
assert.ok(presetStart > sourceEnd && presetEnd > presetStart, 'preset functions not found');
const compiled = ts.transpileModule(
  (source.slice(sourceStart, sourceEnd) + '\n' + source.slice(presetStart, presetEnd)).replace(/^export\s+/gm, ''),
  {
    compilerOptions: {
      module: ts.ModuleKind.None,
      target: ts.ScriptTarget.ES2022,
      removeComments: true,
    },
  }
).outputText;

const expose = `
globalThis.__layoutStore = {
  applyLayoutToDockview,
  handleDockviewLayoutChange,
  resetCurrentModeLayoutToFactory,
  applyCurrentModePropsLeftPreset,
  setDockviewApi,
  getDockviewApi,
};
`;

function createFixture() {
  let clock = 0;
  let nextTimerId = 0;
  const timers = new Map();
  const profileSaves = [];
  const factoryCalls = [];
  const presetCalls = [];
  const state = {
    profileLoaded: true,
    view: 'studio',
    mode: 'escena',
    layouts: { escena: null, rodaje: null },
  };
  const api = {
    toJSON: () => ({ panels: { generic: { id: 'generic' } }, snapshot: clock }),
  };
  const setState = (update) => {
    const patch = typeof update === 'function' ? update(state) : update;
    Object.assign(state, patch);
  };
  const sandbox = {
    state,
    setState,
    applyFactoryLayoutForMode(apiArg, mode) {
      factoryCalls.push([clock, mode, apiArg === api]);
    },
    applyPropsLeftLayoutForMode(apiArg, mode) {
      presetCalls.push([clock, mode, apiArg === api]);
    },
    validateAndSanitizeLayout() {
      return null;
    },
    tr: (text) => text,
    scheduleProfileSave(debounced) {
      profileSaves.push([clock, debounced]);
    },
    window: {
      setTimeout(fn, delay) {
        const id = ++nextTimerId;
        timers.set(id, { at: clock + delay, fn });
        return id;
      },
      clearTimeout(id) {
        timers.delete(id);
      },
    },
  };

  const context = vm.createContext(sandbox);
  vm.runInContext(`${compiled}\n${expose}`, context);
  context.__layoutStore.setDockviewApi(api);

  return {
    get saved() {
      return profileSaves;
    },
    get state() {
      return state;
    },
    get factoryCalls() {
      return factoryCalls;
    },
    get presetCalls() {
      return presetCalls;
    },
    restore(savedLayout = null) {
      context.__layoutStore.applyLayoutToDockview(api, state.mode, savedLayout);
    },
    reset() {
      context.__layoutStore.resetCurrentModeLayoutToFactory();
    },
    preset() {
      context.__layoutStore.applyCurrentModePropsLeftPreset();
    },
    change() {
      context.__layoutStore.handleDockviewLayoutChange();
    },
    tick(target) {
      if (target < clock) {
        throw new Error(`cannot tick backwards from ${clock} to ${target}`);
      }
      for (;;) {
        let dueId = null;
        let due = null;
        for (const [id, timer] of timers) {
          if (
            timer.at <= target &&
            (due === null || timer.at < due.at || (timer.at === due.at && id < dueId))
          ) {
            dueId = id;
            due = timer;
          }
        }
        if (due === null) break;
        timers.delete(dueId);
        clock = due.at;
        due.fn();
      }
      clock = target;
    },
  };
}

const operations = [
  { name: 'restore', explicitSave: false, run: (fixture) => fixture.restore() },
  { name: 'reset', explicitSave: true, run: (fixture) => fixture.reset() },
  { name: 'preset', explicitSave: true, run: (fixture) => fixture.preset() },
];

test('single settle window: change at 49ms is ignored and change at 50ms saves', () => {
  for (const operation of operations) {
    const fixture = createFixture();
    operation.run(fixture);
    const explicit = operation.explicitSave ? [[0, false]] : [];
    assert.deepEqual(fixture.saved, explicit, `${operation.name} explicit save parity`);
    const layoutAfterOperation = fixture.state.layouts.escena;

    fixture.tick(49);
    fixture.change();
    assert.deepEqual(fixture.saved, explicit, `${operation.name} must ignore a 49ms change`);
    assert.equal(fixture.state.layouts.escena, layoutAfterOperation);

    fixture.tick(50);
    fixture.change();
    assert.deepEqual(
      fixture.saved,
      [...explicit, [50, true]],
      `${operation.name} must save a 50ms change`
    );
    assert.equal(fixture.state.layouts.escena.snapshot, 50);
  }
});

test('both presets keep their immediate explicit profile save', () => {
  const resetFixture = createFixture();
  resetFixture.reset();
  assert.deepEqual(resetFixture.saved, [[0, false]]);
  assert.equal(resetFixture.factoryCalls.length, 1);
  assert.equal(resetFixture.presetCalls.length, 0);

  const presetFixture = createFixture();
  presetFixture.preset();
  assert.deepEqual(presetFixture.saved, [[0, false]]);
  assert.equal(presetFixture.presetCalls.length, 1);
  assert.equal(presetFixture.factoryCalls.length, 0);

  for (const fixture of [resetFixture, presetFixture]) {
    fixture.tick(50);
    fixture.change();
    assert.deepEqual(fixture.saved, [
      [0, false],
      [50, true],
    ]);
  }
});

for (const first of operations) {
  for (const second of operations) {
    if (first === second) continue;
    test(`${first.name} followed by ${second.name} at 25ms keeps the latest 50ms window`, () => {
      const fixture = createFixture();
      first.run(fixture);
      fixture.tick(25);
      second.run(fixture);

      const explicit = [];
      if (first.explicitSave) explicit.push([0, false]);
      if (second.explicitSave) explicit.push([25, false]);
      assert.deepEqual(fixture.saved, explicit);

      const layoutAfterSecond = fixture.state.layouts.escena;
      fixture.tick(60);
      fixture.change();
      assert.deepEqual(
        fixture.saved,
        explicit,
        'older timer must not re-enable incidental saves at 60ms'
      );
      assert.equal(fixture.state.layouts.escena, layoutAfterSecond);

      fixture.tick(74);
      fixture.change();
      assert.deepEqual(fixture.saved, explicit);

      fixture.tick(75);
      fixture.change();
      assert.deepEqual(fixture.saved, [...explicit, [75, true]]);
      assert.equal(fixture.state.layouts.escena.snapshot, 75);
    });
  }
}
