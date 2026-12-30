import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { runInNewContext } from 'node:vm';
import ts from 'typescript';

// Evaluate the real source in a fresh, disposable browser-shaped context.
// TypeScript is already the project's compiler; no browser, network or live storage.
const compile = (name) => ts.transpileModule(
  readFileSync(new URL('../src/' + name, import.meta.url), 'utf8'),
  { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } },
).outputText;
const dictionary = { exports: {} };
runInNewContext(compile('en.ts'), { module: dictionary, exports: dictionary.exports });
const source = compile('i18n.ts');

function browser({ saved, language = 'en-US', denyRead = false, denyWrite = false,
  denyStorage = false, denyHistory = false, url = 'https://example.test/studio?scene=42&view=wide#camera' } = {}) {
  let href = url;
  let navigations = 0;
  let value = saved;
  const reload = () => { navigations++; };
  const navigate = (next) => {
    href = new URL(next, href).href;
    navigations++;
  };
  const location = {
    get href() { return href; },
    set href(next) { navigate(next); },
    get search() { return new URL(href).search; },
    get hash() { return new URL(href).hash; },
    get pathname() { return new URL(href).pathname; },
    get origin() { return new URL(href).origin; },
    assign: navigate,
    replace: navigate,
    reload,
  };
  const history = {
    replaceState(_state, _title, next) { if (denyHistory) throw new DOMException('History denied', 'SecurityError'); if (next != null) href = new URL(next, href).href; },
    pushState(_state, _title, next) { if (next != null) href = new URL(next, href).href; },
  };
  const storage = {
    getItem() { if (denyRead || denyStorage) throw new DOMException('Denied', 'SecurityError'); return value ?? null; },
    setItem(_key, next) { if (denyWrite || denyStorage) throw new DOMException('Denied', 'SecurityError'); value = next; },
  };
  function page() {
    const module = { exports: {} };
    const document = { documentElement: { lang: '' } };
    const sandbox = { module, exports: module.exports, document, navigator: { language },
      location, history, URL, URLSearchParams, DOMException,
      require: (name) => { assert.equal(name, './en'); return dictionary.exports; } };
    Object.defineProperty(sandbox, 'localStorage', { get() {
      if (denyStorage) throw new DOMException('Storage denied', 'SecurityError');
      return storage;
    } });
    sandbox.window = sandbox;
    runInNewContext(source, sandbox);
    assert.equal(document.documentElement.lang, module.exports.LANG);
    return module.exports;
  }
  return { page, denyReads() { denyRead = true; }, get href() { return href; }, get saved() { return value; },
    get navigations() { return navigations; } };
}

function unchangedUrl(state) {
  const u = new URL(state.href);
  assert.equal(u.pathname, '/studio');
  assert.equal(u.searchParams.get('scene'), '42');
  assert.equal(u.searchParams.get('view'), 'wide');
  assert.equal(u.hash, '#camera');
}

test('normal local preference and reload are preserved', () => {
  const b = browser({ saved: 'es' });
  assert.equal(b.page().LANG, 'es');
  b.page().setLang('en');
  assert.equal(b.saved, 'en');
  assert.equal(b.navigations, 1);
  assert.equal(b.page().LANG, 'en');
  unchangedUrl(b);
});

test('missing or invalid stored locale falls back to browser language', () => {
  assert.equal(browser({ language: 'es-ES' }).page().LANG, 'es');
  assert.equal(browser({ saved: 'fr', language: 'en-US' }).page().LANG, 'en');
  assert.equal(browser({ saved: 'fr', language: 'es-ES',
    url: 'https://example.test/studio?dsbx_lang=invalid' }).page().LANG, 'es');
});

test('both language choices remain usable when browser storage is inaccessible', () => {
  const b = browser({ denyStorage: true });
  assert.equal(b.page().LANG, 'en');
  assert.doesNotThrow(() => b.page().setLang('es'));
  assert.equal(b.navigations, 1);
  assert.equal(b.page().LANG, 'es');
  unchangedUrl(b);
  b.page().setLang('en');
  assert.equal(b.page().LANG, 'en');
  unchangedUrl(b);
});

test('a write-denied preference cannot mask the user choice after navigation', () => {
  const b = browser({ saved: 'en', denyWrite: true });
  assert.doesNotThrow(() => b.page().setLang('es'));
  assert.equal(b.saved, 'en');
  assert.equal(b.page().LANG, 'es');
  unchangedUrl(b);
});

test('a read-denied preference still allows switching', () => {
  const b = browser({ saved: 'es', denyRead: true, language: 'en-US' });
  assert.equal(b.page().LANG, 'en');
  assert.doesNotThrow(() => b.page().setLang('es'));
  assert.equal(b.page().LANG, 'es');
  unchangedUrl(b);
});

test('a stale fallback does not prevent subsequent normal language selection', () => {
  const b = browser({ saved: 'en',
    url: 'https://example.test/studio?scene=42&view=wide&dsbx_lang=es#camera' });
  assert.equal(b.page().LANG, 'es');
  b.page().setLang('en');
  assert.equal(b.saved, 'en');
  assert.equal(b.page().LANG, 'en');
  assert.equal(b.navigations, 1);
  unchangedUrl(b);
});

test('storage read permission lost after load still respects a new choice', () => {
  const b = browser({ saved: 'en' });
  const page = b.page();
  b.denyReads();
  assert.doesNotThrow(() => page.setLang('es'));
  assert.equal(b.page().LANG, 'es');
  assert.equal(b.navigations, 1);
  unchangedUrl(b);
});

test('if history state cannot be replaced, same-page navigation carries the fallback', () => {
  const b = browser({ denyWrite: true, denyHistory: true });
  assert.doesNotThrow(() => b.page().setLang('es'));
  assert.equal(b.page().LANG, 'es');
  assert.equal(b.navigations, 1);
  unchangedUrl(b);
});
