"""Offline production React / real store fixture for selected-property derivations."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
from playwright.sync_api import sync_playwright
WEB = Path(__file__).resolve().parents[1]
URL = "http://dot-sandbox.test/"

def main():
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node is needed for fixture")
    with tempfile.TemporaryDirectory(prefix="sandbox-props-index-") as directory:
        bundle = Path(directory) / "bundle.js"
        subprocess.run([node, str(Path(__file__).with_name("props-index.fixture.cjs")), str(WEB), str(bundle)], cwd=WEB, check=True, timeout=120)
        options = {"headless": True}
        if os.environ.get("DSBX_CHROMIUM_PATH"):
            options["executable_path"] = os.environ["DSBX_CHROMIUM_PATH"]
        with sync_playwright() as pw:
            browser = pw.chromium.launch(**options)
            try:
                page = browser.new_page()
                page.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html", body="<!doctype html><div id='root'></div>") if route.request.url == URL else route.abort())
                page.goto(URL)
                page.add_script_tag(path=str(bundle))
                page.wait_for_selector(".pgrid")
                initial = page.evaluate("window.initial")
                assert initial["id"] <= 500, initial
                ticks = page.evaluate("window.advance()")
                assert "250" in page.locator(".panel-header").inner_text()
                assert ticks == {"id": 0, "kind": 0}, (initial, ticks)
                replacement = page.evaluate("window.replace()")
                assert "150" in page.locator(".panel-header").inner_text()
                small = page.evaluate("window.small()")
                assert small["id"] <= 3, small
                assert "2" in page.locator(".panel-header").inner_text()
                five = page.evaluate("window.fiveEarly()")
                assert five["id"] <= 15, five
                assert "5" in page.locator(".panel-header").inner_text()
                page.evaluate("window.one()")
                assert page.locator("#f-x").input_value() == "300"
                scene = page.evaluate("window.scene()")
                assert page.locator("#f-scene-name").input_value() == "Scene"
                assert scene["kind"] <= 400, scene
                content = page.locator("#f-scene-name").locator("..").locator("span").last
                text = content.inner_text()
                assert [int(n) for n in re.findall(r"\d+", text)] == [100, 100, 100, 100], text
                assert page.evaluate("window.advance()") == {"id": 0, "kind": 0}
                page.evaluate("window.changeSceneKind()")
                changed = content.inner_text()
                assert [int(n) for n in re.findall(r"\d+", changed)] == [99, 101, 100, 100], changed
                page.evaluate("window.duplicate()")
                assert page.locator("#f-x").input_value() == "11"
                page.evaluate("window.duplicateIndexed()")
                assert page.locator("#f-x").input_value() == "11"
                page.evaluate("window.duplicateSelection()")
                assert "2" in page.locator(".panel-header").inner_text()
                page.evaluate("window.missing()")
                assert page.locator("#f-scene-name").input_value() == "Scene"
                page.evaluate("window.camera()")
                assert page.locator("#f-cam-name").input_value() == "Fixture Camera"
                assert page.evaluate("window.fiveCameras()") == 5
                print("Properties index e2e passed:", initial, ticks, replacement, scene)
            finally:
                browser.close()

if __name__ == "__main__":
    main()
