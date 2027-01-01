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
    require: (name) => {
      if (name === './i18n') return { tr: (x) => x, trMsg: (x) => x };
      if (name === 'react') return { useSyncExternalStore() {} };
      if (name === './shortcuts') return { getDefaultKeymap: () => ({}), sanitizeKeymap: (x) => x };
      if (name === './layout' || name === 'dockview-react') return {};
      throw Error(name);
    },
    fetch: (url, opts) => new Promise((resolve, reject) => {
      assert.equal(url, '/api/camera');
      calls.push({ resolve, reject });
    }),
  });
  exports.resetStudioState();
  return { api: exports, calls };
}

const response = (camId) => ({
  status: 200,
  ok: true,
  json: async () => ({ ok: true, cam: { cam_id: camId } }),
});

function deferred() {
  let resolve;
  const promise = new Promise((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

test('obsolete visual status request failure cannot turn off current connection', async () => {
  const { api, calls } = fixture();
  const a = api.fetchCameraLive();
  const b = api.fetchCameraLive();
  calls[1].resolve(response('new'));
  await b;
  assert.equal(api.getState().sinBackend, false);
  calls[0].reject(Error('earlier request failed'));
  await a;
  assert.equal(api.getState().sinBackend, false);
});

test('older visual snapshot cannot overwrite newer accepted snapshot', async () => {
  const { api, calls } = fixture();
  const a = api.fetchCameraLive();
  const b = api.fetchCameraLive();
  calls[1].resolve(response('new'));
  await b;
  calls[0].resolve(response('old'));
  await a;
  assert.equal(api.getState().camLive.cam.cam_id, 'new');
});

test('current request failure reports offline', async () => {
  const { api, calls } = fixture();
  const a = api.fetchCameraLive();
  calls[0].reject(Error('offline'));
  await a;
  assert.equal(api.getState().sinBackend, true);
});

test('later-arriving good response recovers after transient failure', async () => {
  const { api, calls } = fixture();
  const a = api.fetchCameraLive();
  const b = api.fetchCameraLive();
  calls[1].reject(Error('offline'));
  await b;
  assert.equal(api.getState().sinBackend, true);
  calls[0].resolve(response('recover'));
  await a;
  assert.equal(api.getState().sinBackend, false);
});

test('delayed older body cannot overwrite a newer accepted snapshot', async () => {
  const { api, calls } = fixture();
  const older = api.fetchCameraLive();
  const newer = api.fetchCameraLive();
  const olderStarted = deferred();
  const newerStarted = deferred();
  const olderBody = deferred();
  const newerBody = deferred();

  calls[0].resolve({
    status: 200,
    ok: true,
    json: () => {
      olderStarted.resolve();
      return olderBody.promise;
    },
  });
  calls[1].resolve({
    status: 200,
    ok: true,
    json: () => {
      newerStarted.resolve();
      return newerBody.promise;
    },
  });

  await Promise.all([olderStarted.promise, newerStarted.promise]);
  newerBody.resolve({ ok: true, cam: { cam_id: 'new-body' } });
  await newer;
  olderBody.resolve({ ok: true, cam: { cam_id: 'old-body' } });
  await older;

  assert.equal(api.getState().camLive.cam.cam_id, 'new-body');
});

test('older failure cannot mark offline while newer HTTP success body is pending', async () => {
  const { api, calls } = fixture();
  const older = api.fetchCameraLive();
  const newer = api.fetchCameraLive();
  const newerStarted = deferred();
  const newerBody = deferred();

  calls[1].resolve({
    status: 200,
    ok: true,
    json: () => {
      newerStarted.resolve();
      return newerBody.promise;
    },
  });
  await newerStarted.promise;

  calls[0].reject(Error('earlier request failed'));
  await older;
  assert.equal(api.getState().sinBackend, false);

  newerBody.resolve({ ok: true, cam: { cam_id: 'new-http' } });
  await newer;
  assert.equal(api.getState().sinBackend, false);
  assert.equal(api.getState().camLive.cam.cam_id, 'new-http');
});

test('valid current status/parity', async () => {
  const { api, calls } = fixture();
  const older = api.fetchCameraLive();
  const current = api.fetchCameraLive();
  calls[0].reject(Error('older offline'));
  await older;
  assert.equal(api.getState().sinBackend, true);
  calls[1].resolve(response('current'));
  await current;
  assert.equal(api.getState().sinBackend, false);
  assert.equal(api.getState().camLive.cam.cam_id, 'current');
});

test('valid empty object snapshot remains accepted', async () => {
  const { api, calls } = fixture();
  const current = api.fetchCameraLive();
  calls[0].resolve({ status: 200, ok: true, json: async () => ({}) });
  await current;
  assert.equal(api.getState().sinBackend, false);
  assert.ok(api.getState().camLive);
  assert.equal(Object.keys(api.getState().camLive).length, 0);
});

test('ordinary newer invalid body does not eclipse older valid snapshot', async () => {
  const { api, calls } = fixture();
  const older = api.fetchCameraLive();
  const newerInvalid = api.fetchCameraLive();
  calls[1].resolve({ status: 200, ok: true, json: async () => null });
  await newerInvalid;
  calls[0].resolve(response('older-valid'));
  await older;
  assert.equal(api.getState().camLive.cam.cam_id, 'older-valid');

  const accepted = api.fetchCameraLive();
  const laterInvalid = api.fetchCameraLive();
  calls[2].resolve(response('still-valid'));
  await accepted;
  calls[3].resolve({ status: 200, ok: true, json: async () => 42 });
  await laterInvalid;
  assert.equal(api.getState().camLive.cam.cam_id, 'still-valid');
  assert.equal(api.getState().sinBackend, false);
});
