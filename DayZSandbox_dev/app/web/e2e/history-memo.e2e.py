"""Offline production React / real coedit store fixture for history derivation reuse."""
from __future__ import annotations
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from playwright.sync_api import sync_playwright

WEB = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).with_name("history-memo.fixture.cjs")
URL = "http://dot-sandbox.test/"


def main():
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node is needed for the isolated fixture")
    with tempfile.TemporaryDirectory(prefix="sandbox-history-memo-") as directory:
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
                page.wait_for_function("window.ready === true")
                rows = page.locator(".hrow")
                assert rows.count() == 500
                assert rows.first.get_attribute("data-batch") == "batch499"
                assert rows.last.get_attribute("data-batch") == "batch0"
                assert page.locator("[data-batch=batch0]").get_attribute("class") == "hrow off"
                assert "fixture" in page.locator("[data-batch=batch42]").get_attribute("title")
                first_age = rows.first.locator(".age").inner_text()
                initial = page.evaluate("window.initial")
                ticks = page.evaluate("window.advance()")
                assert ticks == {"ops": 0, "label": 0, "partial": 0}, ticks
                assert rows.first.locator(".age").inner_text() != first_age
                buttons = page.locator("[role=group] button")
                buttons.nth(2).click()
                assert rows.count() == 250
                assert rows.first.get_attribute("data-batch") == "batch498"
                buttons.nth(1).click()
                assert rows.count() == 250
                assert rows.first.get_attribute("data-batch") == "batch499"
                buttons.nth(0).click()
                redo = page.evaluate("window.addRedo()")
                assert rows.count() == 501
                assert rows.first.get_attribute("data-batch") == "redo-last"
                assert page.locator("[data-batch=batch0]").get_attribute("class") == "hrow"
                assert rows.first.locator(".age").inner_text() != rows.nth(1).locator(".age").inner_text()
                page.evaluate("window.replaceExisting()")
                replacement = page.locator("[data-batch=batch42]")
                assert replacement.get_attribute("data-autor") == "human"
                assert "Replacement" in replacement.locator(".lbl").inner_text()
                assert replacement.get_attribute("title") == "replacement \u00b7 z"
                buttons.nth(2).click()
                assert rows.count() == 249
                buttons.nth(1).click()
                assert rows.count() == 252
                buttons.nth(0).click()
                page.evaluate("window.empty()")
                assert rows.count() == 0 and page.locator(".empty p").is_visible()
                true_empty = page.locator(".empty p").inner_text()
                page.evaluate("window.gap()")
                assert rows.count() == 1 and page.locator(".hist-note").is_visible()
                buttons.nth(2).click()
                assert rows.count() == 0 and page.locator(".empty p").inner_text() != true_empty
                print("History memo e2e passed:", initial, ticks, redo)
            finally:
                browser.close()


if __name__ == "__main__":
    main()
