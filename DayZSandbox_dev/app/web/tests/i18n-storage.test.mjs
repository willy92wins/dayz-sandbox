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
  let replacements = 0;
  let assignments = 0;
  let reloads = 0;
  let value = saved;
  const reload = () => { navigations++; reloads++; };
  const navigate = (next) => {
    href = new URL(next, href).href;
    navigations++;
  };
  const location = {
    get href() { return href; },
    set href(next) { assignments++; navigate(next); },
    get search() { return new URL(href).search; },
    get hash() { return new URL(href).hash; },
    get pathname() { return new URL(href).pathname; },
    get origin() { return new URL(href).origin; },
    assign(next) { assignments++; navigate(next); },
    replace(next) { replacements++; navigate(next); },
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
    get navigations() { return navigations; }, get replacements() { return replacements; },
    get assignments() { return assignments; }, get reloads() { return reloads; } };
}

function unchangedUrl(state) {
  const u = new URL(state.href);
  assert.equal(u.origin, 'https://example.test');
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
  assert.equal(new URL(b.href).searchParams.has('dsbx_lang'), false);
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
  assert.equal(b.replacements, 1);
  assert.equal(b.assignments, 0);
  assert.equal(b.reloads, 0);
  unchangedUrl(b);
});


test('fallback preserves raw unrelated query segments, including bare flags and encoding', () => {
  const b = browser({ denyWrite: true,
    url: 'https://example.test/studio?scene=a%20b&preview#camera' });
  b.page().setLang('es');
  const u = new URL(b.href);
  assert.equal(u.searchParams.get('dsbx_lang'), 'es');
  assert.equal(u.search.slice(1).split('&').filter(s => !s.startsWith('dsbx_lang=')).join('&'),
    'scene=a%20b&preview');
  assert.equal(u.hash, '#camera');
  assert.equal(u.origin, 'https://example.test');
});

test('confirmed storage write removes encoded and duplicate language keys only', () => {
  const b = browser({ saved: 'en',
    url: 'https://example.test/studio?scene=a%20b&dsbx%5Flang=es&preview&dsbx_lang=en#camera' });
  assert.equal(b.page().LANG, 'es');
  b.page().setLang('en');
  const u = new URL(b.href);
  assert.equal(u.search, '?scene=a%20b&preview');
  assert.equal(u.hash, '#camera');
  assert.equal(b.page().LANG, 'en');
  assert.equal(b.reloads, 1);
});

test('URL fallback consolidates duplicate language overrides without editing other segments', () => {
  const b = browser({ denyWrite: true,
    url: 'https://example.test/studio?dsbx%5Flang=es&scene=a%20b&preview&dsbx_lang=en#camera' });
  b.page().setLang('es');
  const u = new URL(b.href);
  assert.deepEqual(u.searchParams.getAll('dsbx_lang'), ['es']);
  assert.equal(u.search.slice(1).split('&').filter(s => !s.startsWith('dsbx_lang=')).join('&'),
    'scene=a%20b&preview');
  assert.equal(u.hash, '#camera');
  assert.equal(b.page().LANG, 'es');
  assert.equal(b.navigations, 1);
});

test('history status suffixes are rendered in both supported languages', async () => {
  const React = await import('react');
  const jsxRuntime = await import('react/jsx-runtime');
  const { renderToStaticMarkup } = await import('react-dom/server');
  const src = ts.transpileModule(
    readFileSync(new URL('../src/panels/HistoryPanel.tsx', import.meta.url), 'utf8'),
    { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
      jsx: ts.JsxEmit.ReactJSX } },
  ).outputText;
  const coedit = {
    useCoedit: () => ({ historyGap: false, batches: [
      { batch: 'base', rev: 1, author: { role: 'human' }, label: 'Original title', at_ms: 0, ops: [] },
      { batch: 'undone', rev: 2, author: { role: 'human' }, label: 'Undo target', at_ms: 0, ops: [] },
      { batch: 'partial', rev: 3, author: { role: 'ai' }, label: 'Partial target', at_ms: 0, ops: [],
        partial: [{ target: 't', field: 'f' }] },
      { batch: 'both', rev: 4, author: { role: 'ai' }, label: 'Both target', at_ms: 0, ops: [],
        partial: [{ target: 't', field: 'f' }] },
    ] }),
    batchLabel: (b) => b.label,
    formatAgo: () => '',
    undoneBatches: () => new Set(['undone', 'both']),
  };
  function render(lang) {
    const module = { exports: {} };
    const imports = { react: React, 'react/jsx-runtime': jsxRuntime,
      '../coedit': coedit, '../i18n': browser({ saved: lang }).page() };
    runInNewContext(src, { module, exports: module.exports, require: (name) => {
      assert.ok(name in imports, name);
      return imports[name];
    } });
    const html = renderToStaticMarkup(React.createElement(module.exports.HistoryPanel));
    const result = {};
    for (const id of ['base', 'undone', 'partial', 'both']) {
      const row = html.match(new RegExp('data-batch="' + id + '"[\\s\\S]*?<span class="lbl">([\\s\\S]*?)</span>'));
      assert.ok(row, id + ' is rendered');
      result[id] = row[1];
    }
    return result;
  }
  assert.deepEqual(render('es'), { base: 'Original title', undone: 'Undo target · deshecha',
    partial: 'Partial target · parcial', both: 'Both target · deshecha · parcial' });
  assert.deepEqual(render('en'), { base: 'Original title', undone: 'Undo target · undone',
    partial: 'Partial target · partial', both: 'Both target · undone · partial' });
});

test('validation View is disabled for missing targets but enabled for existing targets', async () => {
  const React = await import('react');
  const jsxRuntime = await import('react/jsx-runtime');
  const { renderToStaticMarkup } = await import('react-dom/server');
  const src = ts.transpileModule(
    readFileSync(new URL('../src/panels/ValidationPanel.tsx', import.meta.url), 'utf8'),
    { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
      jsx: ts.JsxEmit.ReactJSX } },
  ).outputText;
  function render(lang, ambiente) {
    const i18n = browser({ saved: lang }).page();
    const writes = [];
    const state = { mode: 'escena', doc: { entities: [{ id: 'existing' }], ambiente },
      validationErrors: [
        { id: 'stale', pointer: '/entities/0/x', targetId: 'deleted', field: 'x', msg: 'Stale', code: 'E' },
        { id: 'valid', pointer: '/entities/1/x', targetId: 'existing', field: 'x', msg: 'Valid', code: 'E' },
        { id: 'amb', pointer: '/ambiente/sky', targetId: 'ambiente', field: 'sky', msg: 'Environment', code: 'E' },
        { id: 'general', pointer: '/entities', targetId: null, field: null, msg: 'General', code: 'E' },
      ] };
    const module = { exports: {} };
    const imports = { react: React, 'react/jsx-runtime': jsxRuntime, '../i18n': i18n,
      '../layout': { openOrFocusPanel() {} },
      '../store': { useStudioStore: () => state, getDockviewApi: () => null, setState: (x) => writes.push(x) } };
    runInNewContext(src, { module, exports: module.exports, require: (name) => {
      assert.ok(name in imports, name);
      return imports[name];
    } });
    const html = renderToStaticMarkup(React.createElement(module.exports.ValidationPanel));
    const rows = [...html.matchAll(/<li\b[^>]*data-error-pointer="([^"]*)"[^>]*>([\s\S]*?)<\/li>/g)];
    assert.equal(rows.length, 4);
    assert.deepEqual(writes, [], 'render does not navigate');
    return Object.fromEntries(rows.map((m) => {
      const button = m[2].match(/<button\b[^>]*>/)?.[0];
      return [m[1], { button: Boolean(button), disabled: Boolean(button && /\sdisabled(?:=|\s|>)/.test(button)),
        missing: m[2].includes(i18n.tr('Ya no existe')) }];
    }));
  }
  for (const lang of ['en', 'es']) {
    const normal = render(lang, {});
    assert.deepEqual(normal['/entities/0/x'], { button: true, disabled: true, missing: true });
    assert.deepEqual(normal['/entities/1/x'], { button: true, disabled: false, missing: false });
    assert.deepEqual(normal['/ambiente/sky'], { button: true, disabled: false, missing: false });
    assert.deepEqual(normal['/entities'], { button: false, disabled: false, missing: false });
    assert.deepEqual(render(lang, null)['/ambiente/sky'], { button: true, disabled: true, missing: true });
  }
});

test('history distinguishes genuinely empty session from empty author filter in both languages', async () => {
  const React = await import('react');
  const jsxRuntime = await import('react/jsx-runtime');
  const { renderToStaticMarkup } = await import('react-dom/server');
  const src = ts.transpileModule(
    readFileSync(new URL('../src/panels/HistoryPanel.tsx', import.meta.url), 'utf8'),
    { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022,
      jsx: ts.JsxEmit.ReactJSX } },
  ).outputText;
  const batch = role => ({batch: role, rev: 1, author: {role}, label: role, at_ms: 0, ops: []});
  function render(lang, filter, batches, historyGap=false) {
    const module = {exports:{}};
    const coedit={useCoedit:()=>({batches,historyGap}),batchLabel:b=>b.label,formatAgo:()=>'',undoneBatches:()=>new Set()};
    const imports={react:{...React,useState:()=>[filter,()=>{}]},'react/jsx-runtime':jsxRuntime,
      '../coedit':coedit,'../i18n':browser({saved:lang}).page()};
    runInNewContext(src,{module,exports:module.exports,require:n=>{assert.ok(n in imports,n);return imports[n];}});
    return renderToStaticMarkup(React.createElement(module.exports.HistoryPanel));
  }
  for(const lang of ['en','es']){
    const empty=lang==='en'?'No changes yet in this backend session.':'Todav\u00eda no hay cambios en esta sesi\u00f3n del backend.';
    const filtered=lang==='en'?'No changes match this filter.':'No hay cambios que coincidan con este filtro.';
    for(const filter of ['todas','tuyas','ia']) {
      assert.ok(render(lang,filter,[]).includes(empty),'empty session must retain existing copy');
    }
    for(const [filter,role] of [['ia','human'],['tuyas','ai']]){
      const html=render(lang,filter,[batch(role)]);
      assert.ok(html.includes(filtered),'filter hides recorded changes');
      assert.ok(!html.includes(empty),'must not assert there are no changes in this session');
      assert.ok(!html.includes('data-batch='));
    }
    const all=render(lang,'todas',[batch('human'),batch('ai')],true);
    assert.ok(all.includes('data-batch="human"')&&all.includes('data-batch="ai"'));
    assert.ok(all.includes('hist-note'));
    assert.ok(!all.includes(empty)&&!all.includes(filtered));
  }
});