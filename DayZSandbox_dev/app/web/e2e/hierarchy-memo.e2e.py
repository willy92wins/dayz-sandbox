import os,shutil,subprocess,tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright
r=Path(__file__).resolve().parent;web=r.parent
with tempfile.TemporaryDirectory() as d:
 bundle=Path(d)/'bundle.js';subprocess.run([shutil.which('node'),str(r/'hierarchy-memo.fixture.cjs'),str(web),str(bundle)],check=True,cwd=web)
 with sync_playwright() as pw:
  opts={"headless":True}
  if os.environ.get("DSBX_CHROMIUM_PATH"):opts["executable_path"]=os.environ["DSBX_CHROMIUM_PATH"]
  b=pw.chromium.launch(**opts)
  try:
   page=b.new_page();page.route('**/*',lambda route:route.fulfill(status=200,content_type='text/html',body="<div id='root'></div>") if route.request.url=='http://hierarchy.test/' else route.abort());page.goto('http://hierarchy.test/');page.add_script_tag(path=str(bundle));page.wait_for_selector('[role=treeitem]');assert page.locator('[role=treeitem]').count()==502;assert page.locator('[role=treeitem][aria-selected=true]').count()==250
   initial=page.evaluate('window.initial');ticks=page.evaluate('window.advance()');assert page.locator('[role=treeitem][aria-selected=true]').count()==250;assert page.locator('[role=treeitem][tabindex="0"]').count()==1
   page.evaluate('window.replace()');assert page.locator('[role=treeitem]').count()==402;assert page.locator('[role=treeitem][aria-selected=true]').count()==150
   page.evaluate('window.empty()');assert page.locator('[role=treeitem]').count()==2;assert page.locator('[role=treeitem][tabindex="0"]').get_attribute('data-tree-id')=='ambiente'
   page.evaluate('window.restore()');assert page.locator('[role=treeitem]').count()==402
   item=lambda i:page.locator(f'[data-tree-id=entity{i}]')
   item(0).click();item(8).click(modifiers=['Shift']);assert page.locator('[role=treeitem][aria-selected=true]').count()==3
   item(4).click(modifiers=['Control']);assert page.locator('[role=treeitem][aria-selected=true]').count()==2
   item(0).focus();item(0).press('ArrowDown');assert page.locator('[role=treeitem][aria-selected=true]').get_attribute('data-tree-id')=='entity4'
   page.locator('[data-tree-id=camera-fixture]').click();assert page.locator('[role=treeitem][aria-selected=true]').get_attribute('data-tree-id')=='camera-fixture'
   page.evaluate('window.touch()');badge=item(0).locator('[data-ia-reciente]');assert badge.count()==1
   before=badge.inner_text();page.evaluate('window.age(2000)');assert badge.inner_text()!=before
   page.evaluate('window.age(9000)');assert badge.count()==0
   page.evaluate('window.modify()');assert page.locator('[role=treeitem]').count()==3
   assert item(0).locator('.name').inner_text()=='Replacement'
   assert page.locator('[data-tree-id=camera-replaced]').locator('.name').inner_text()=='Replacement Camera'
   page.locator('input[type=search]').fill('entity0');assert page.locator('[data-entity-id=entity0]').count()==1
   page.locator('input[type=search]').fill('replacement');assert page.locator('[data-entity-id=entity0]').count()==1
   assert ticks['kind']<=3000 and ticks['name']<=3000 and ticks['includes']==0, ticks
   nav_sets=page.evaluate('window.emptySelectionIndex()');assert nav_sets==0, nav_sets
   assert page.locator('[role=treeitem][aria-selected=true]').count()==0
   assert page.locator('[role=treeitem][tabindex="0"]').get_attribute('data-tree-id')=='ambiente'
   print('actual mounted hierarchy memo',initial,ticks)
  finally:b.close()
