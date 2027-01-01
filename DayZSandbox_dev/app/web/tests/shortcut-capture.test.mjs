import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import test from 'node:test';
const require = createRequire(import.meta.url);
const ts = require('typescript');
const compile = source => ts.transpileModule(source, {compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const shortcutSource = readFileSync(new URL('../src/shortcuts.ts', import.meta.url), 'utf8');
const app = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8');
const start = app.indexOf('const onKeyDown = (e: KeyboardEvent) => {');
const end = app.indexOf('window.addEventListener("keydown", onKeyDown);',start);
assert.ok(start >= 0 && end > start);
const transformed = compile(app.slice(start,end)+'\nglobalThis.handler = onKeyDown;');
const tr = (message,...args) => message.replace(/\{(\d+)\}/g,(_,n)=>args[n]??'');
const mod={exports:{}};
vm.runInNewContext(compile(shortcutSource),{module:mod,exports:mod.exports,require:n=>{assert.equal(n,'./i18n');return {tr};}});
const shortcuts=mod.exports;
function fixture(action='guardar') {
  const state={view:'studio',shortcutsOpen:true,keymap:shortcuts.getDefaultKeymap()};
  const updates=[];let msg=null;
  const context=vm.createContext({...shortcuts,tr,capturing:action,conflict:null,getState:()=>state,
    setCapturing:v=>{context.capturing=v;},setCaptureMsg:v=>{msg=v;},setConflict:v=>{context.conflict=v;},
    updateShortcutBinding:(id,combo)=>{updates.push([id,combo]);state.keymap[id]=combo;}});
  vm.runInContext(transformed,context);
  function press(key,mods={}){let prevented=0;context.handler({key,target:null,ctrlKey:false,metaKey:false,altKey:false,shiftKey:false,preventDefault(){prevented++;},...mods});return prevented;}
  return {state,updates,press,get capturing(){return context.capturing;},get msg(){return msg;},get conflict(){return context.conflict;}};
}
for(const key of ['Dead','Unidentified','F13']) test(`unsupported ${key} leaves capture active and the keymap untouched`,()=>{
  const f=fixture();assert.equal(shortcuts.isValidCombo(key),false);assert.equal(f.press(key),1);assert.equal(f.capturing,'guardar');assert.equal(f.updates.length,0);assert.ok(f.msg);assert.equal(f.state.keymap.guardar,'Ctrl+S');
});
test('valid binding round-trips through the saved-profile sanitizer',()=>{const f=fixture();assert.equal(f.press('k',{ctrlKey:true}),1);assert.deepEqual(f.updates,[['guardar','Ctrl+K']]);assert.equal(f.capturing,null);assert.equal(shortcuts.sanitizeKeymap(f.state.keymap).keymap.guardar,'Ctrl+K');});
test('browser-reserved and mandatory-conflicting combinations keep capture open',()=>{const f=fixture();f.press('t',{ctrlKey:true});assert.equal(f.capturing,'guardar');assert.equal(f.updates.length,0);assert.match(f.msg,/navegador/);f.press('Enter',{ctrlKey:true});assert.equal(f.capturing,'guardar');assert.equal(f.updates.length,0);assert.match(f.msg,/no puede quedarse/);});
test('a modifier alone does not bind and Escape still cancels',()=>{const f=fixture();assert.equal(f.press('Control',{ctrlKey:true}),0);assert.equal(f.capturing,'guardar');assert.equal(f.press('Escape'),1);assert.equal(f.capturing,null);assert.equal(f.updates.length,0);});

function conflictFixture(){
  for(const id of Object.keys(shortcuts.getDefaultKeymap())){
    if(id==='guardar') continue;
    const f=fixture();
    f.state.keymap[id]='Ctrl+K';
    f.press('k',{ctrlKey:true});
    if(f.conflict) return f;
  }
  assert.fail('no non-mandatory shortcut to conflict with');
}
test('IME composition leaves capture open and does not bind or cancel',()=>{
  for(const ime of [{isComposing:true},{keyCode:229}]){
    const f=fixture();
    assert.equal(f.press('k',{ctrlKey:true,...ime}),0);
    assert.equal(f.capturing,'guardar');
    assert.equal(f.updates.length,0);
    assert.equal(f.msg,null);
    assert.equal(f.press('Escape',ime),0);
    assert.equal(f.capturing,'guardar');
    assert.equal(f.press('Escape'),1);
    assert.equal(f.capturing,null);
  }
});
test('IME composition never cancels a conflict and ordinary Escape still does',()=>{
  for(const ime of [{isComposing:true},{keyCode:229}]){
    const f=conflictFixture();
    assert.ok(f.conflict);
    assert.equal(f.press('Escape',ime),0);
    assert.ok(f.conflict);
    assert.equal(f.state.shortcutsOpen,true);
    assert.equal(f.press('Escape'),1);
    assert.equal(f.conflict,null);
    assert.equal(f.state.shortcutsOpen,true);
  }
});
test('IME composition never closes the open shortcut dialog',()=>{
  for(const ime of [{isComposing:true},{keyCode:229}]){
    const f=fixture(null);
    assert.equal(f.press('Escape',ime),0);
    assert.equal(f.press('k',{ctrlKey:true,...ime}),0);
    assert.equal(f.state.shortcutsOpen,true);
  }
});
