import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import test from 'node:test';

const require = createRequire(import.meta.url);
const ts = require('typescript');
const source = readFileSync(new URL('../src/store.ts', import.meta.url), 'utf8');
const code = ts.transpileModule(source, {
  compilerOptions: {
    module: ts.ModuleKind.CommonJS,
    target: ts.ScriptTarget.ES2022,
  },
}).outputText;

function fixture() {
  const calls = [];
  const exports = {};
  vm.runInNewContext(code, {
    exports,
    performance,
    window: { setInterval: () => 1, clearInterval() {} },
    require: (n) => {
      if (n === './i18n') return { tr: (x) => x, trMsg: (x) => x };
      if (n === 'react') return { useSyncExternalStore() {} };
      if (n === './shortcuts') return { getDefaultKeymap: () => ({}), sanitizeKeymap: (x) => x };
      if (n === './layout' || n === 'dockview-react') return {};
      throw Error(n);
    },
    fetch: (url, opts) => new Promise((resolve, reject) => {
      assert.equal(url, '/api/take');
      calls.push({ resolve, reject });
    }),
  });
  exports.resetStudioState();
  return { api: exports, calls };
}

const snapshot = (id) => ({
  ok: true,
  take: id ? { take_id: id, state: 'rodando' } : null,
  checks: {},
  in_world: false,
});

const response = (body = snapshot(null), json = async () => body) => ({
  status: 200,
  ok: true,
  json,
});

test('obsolete take polling error does not turn off current backend status', async () => {
  const { api, calls } = fixture();
  const a = api.fetchTakeLive(), b = api.fetchTakeLive();
  calls[1].resolve(response());
  await b;
  assert.equal(api.getState().sinBackend, false);
  calls[0].reject(Error('earlier request failed'));
  await a;
  assert.equal(api.getState().sinBackend, false);
});

test('current request failure still reports backend offline', async () => {
  const { api, calls } = fixture();
  const a = api.fetchTakeLive();
  calls[0].reject(Error('offline'));
  await a;
  assert.equal(api.getState().sinBackend, true);
});

test('later-arriving good response recovers after transient failure', async () => {
  const { api, calls } = fixture();
  const a = api.fetchTakeLive(), b = api.fetchTakeLive();
  calls[1].reject(Error('offline'));
  await b;
  assert.equal(api.getState().sinBackend, true);
  calls[0].resolve(response());
  await a;
  assert.equal(api.getState().sinBackend, false);
});

test('newer HTTP response with delayed body keeps backend alive and later applies body', async () => {
  const { api, calls } = fixture();
  const a = api.fetchTakeLive(), b = api.fetchTakeLive();
  let releaseNewer, markBodyStarted;
  const newerBody = new Promise((resolve) => { releaseNewer = resolve; });
  const bodyStarted = new Promise((resolve) => { markBodyStarted = resolve; });
  calls[1].resolve(response(snapshot('newer'), () => {
    markBodyStarted();
    return newerBody;
  }));
  await bodyStarted;
  calls[0].reject(Error('earlier request failed'));
  await a;
  assert.equal(api.getState().sinBackend, false);
  releaseNewer(snapshot('newer'));
  await b;
  assert.equal(api.getState().sinBackend, false);
  assert.equal(api.getState().takeLive?.take?.take_id, 'newer');
});

test('ordinary snapshot order keeps newer accepted snapshot when older body arrives late', async () => {
  const { api, calls } = fixture();
  const a = api.fetchTakeLive(), b = api.fetchTakeLive();
  calls[1].resolve(response(snapshot('newer')));
  await b;
  assert.equal(api.getState().takeLive?.take?.take_id, 'newer');
  calls[0].resolve(response(snapshot('older')));
  await a;
  assert.equal(api.getState().takeLive?.take?.take_id, 'newer');
  assert.equal(api.getState().sinBackend, false);
});
