"""Offline production React / real store fixture for validation target index."""
from __future__ import annotations
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from playwright.sync_api import sync_playwright

WEB = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).with_name("validation-index.fixture.cjs")
URL = "http://dot-sandbox.test/"


def main():
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node is needed for the isolated fixture")
    with tempfile.TemporaryDirectory(prefix="sandbox-validation-index-") as directory:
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
                rows = page.locator(".val-item")
                page.wait_for_selector(".val-item")
                assert rows.count() == 43
                initial = page.evaluate("window.initial")
                assert initial == 500, initial
                ticks = page.evaluate("window.advance()")
                assert ticks == 0, ticks
                assert rows.nth(40).locator("button").is_disabled()
                assert rows.nth(41).locator("button").count() == 0
                assert rows.nth(42).locator("button").is_enabled()
                removed = page.evaluate("window.removeTarget()")
                assert removed == 480, removed
                assert rows.nth(0).locator("button").is_enabled()
                assert rows.nth(39).locator("button").is_disabled()
                rows.nth(0).locator("button").click()
                assert page.evaluate("window.selection()") == {"selectedIds":["entity460"],"pendingFocusField":{"targetId":"entity460","field":"x"}}
                assert page.evaluate("window.onlyNonEntity()") == 0
                assert rows.count() == 3
                assert rows.nth(0).locator("button").count() == 0
                assert rows.nth(1).locator("button").is_enabled()
                assert rows.nth(2).locator("button").count() == 0
                assert page.evaluate("window.advance()") == 0
                assert page.evaluate("window.restoreNotices()") == 480
                assert rows.count() == 43
                assert rows.nth(39).locator("button").is_disabled()
                print("Validation index e2e passed:", initial, ticks, removed)
            finally:
                browser.close()


if __name__ == "__main__":
    main()
