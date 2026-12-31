"""Local production React / real store fixture for AddPanel derived-data reuse."""
from __future__ import annotations
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from playwright.sync_api import sync_playwright

WEB = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).with_name("add-panel-memo.fixture.cjs")
URL = "http://dot-sandbox.test/"


def main():
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node is needed for the isolated fixture")
    with tempfile.TemporaryDirectory(prefix="sandbox-add-memo-") as directory:
        bundle = Path(directory) / "bundle.js"
        subprocess.run([node, str(FIXTURE), str(WEB), str(bundle)], cwd=WEB, check=True, timeout=120)
        options = {"headless": True}
        chrome = os.environ.get("DSBX_CHROMIUM_PATH")
        if chrome:
            options["executable_path"] = chrome
        with sync_playwright() as pw:
            browser = pw.chromium.launch(**options)
            try:
                page = browser.new_page()
                page.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html", body="<!doctype html><div id='root'></div>") if route.request.url == URL else route.abort())
                page.goto(URL)
                page.add_script_tag(path=str(bundle))
                rows = page.locator("[data-cls]")
                page.wait_for_selector("[data-cls]")
                assert rows.count() == 111
                assert page.locator("[data-budget=objeto] b").inner_text().strip() == "250 / 250"
                assert rows.first.get_attribute("aria-disabled") == "true"
                initial = page.evaluate("window.initial")
                assert initial["kind"] <= 1000, initial
                assert initial["name"] == 500, initial
                ticks = page.evaluate("window.advance()")
                assert ticks == {"kind": 0, "name": 0}, ticks
                assert rows.count() == 111
                qchange = page.evaluate("window.changeQuery()")
                assert qchange["kind"] == 0 and qchange["name"] == 500, qchange
                assert rows.count() == 111 and rows.first.get_attribute("data-cls") == "FixtureProp2"
                cchange = page.evaluate("window.replaceClasses()")
                assert cchange["kind"] == 0 and cchange["name"] == 2, cchange
                assert rows.count() == 2
                assert rows.first.get_attribute("data-cls") == "FixtureProp201"
                echange = page.evaluate("window.replaceEntities()")
                assert echange["kind"] <= 400 and echange["name"] == 0, echange
                assert page.locator("[data-budget=objeto] b").inner_text().strip() == "100 / 250"
                assert rows.first.get_attribute("aria-disabled") is None
                search = page.locator("#libq")
                search.fill("no-match")
                assert rows.count() == 0
                assert page.locator(".panel-body .empty").count() == 1
                search.fill("")
                assert rows.count() == 2
                search.focus()
                search.press("ArrowDown")
                assert page.evaluate("document.activeElement.dataset.cls") == "FixtureProp201"
                page.locator("[role=tab]").nth(2).click()
                assert rows.count() == 1
                assert rows.first.get_attribute("data-cls") == "GenericAnimal"
                assert page.locator("[data-budget=animal] b").inner_text().strip() == "100 / 500"
                print("AddPanel memo e2e passed:", initial, ticks, qchange, cchange, echange)
            finally:
                browser.close()


if __name__ == "__main__":
    main()
