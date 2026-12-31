"""Offline production React / real store fixture for delayed property focus."""
from __future__ import annotations
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from playwright.sync_api import sync_playwright

WEB = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).with_name("props-focus.fixture.cjs")
URL = "http://dot-sandbox.test/"


def main():
    node = shutil.which("node")
    if not node:
        raise RuntimeError("Node is needed for the isolated fixture")
    with tempfile.TemporaryDirectory(prefix="sandbox-props-focus-") as directory:
        bundle = Path(directory) / "bundle.js"
        subprocess.run([node, str(FIXTURE), str(WEB), str(bundle)], cwd=WEB, check=True, timeout=120)
        options = {"headless": True}
        chrome = os.environ.get("DSBX_CHROMIUM_PATH")
        if chrome:
            options["executable_path"] = chrome
        with sync_playwright() as pw:
            browser = pw.chromium.launch(**options)
            try:
                def run(scenario):
                    page = browser.new_page()
                    page.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html", body="<!doctype html><button id='outside'>Outside</button><div id='root'></div>") if route.request.url == URL else route.abort())
                    page.goto(URL)
                    page.add_script_tag(path=str(bundle))
                    page.wait_for_selector("#f-x")
                    page.evaluate(f"window.{scenario}()")
                    page.wait_for_timeout(160)
                    result = page.evaluate("window.current()")
                    page.close()
                    return result

                normal = run("normal")
                assert normal["selected"] == ["a"] and normal["id"] == "f-x" and normal["value"] == "10", normal
                delayed = run("delayed")
                assert delayed["selected"] == ["a"] and delayed["id"] == "f-x" and delayed["value"] == "10", delayed
                stale = run("race")
                assert stale["selected"] == ["b"] and stale["id"] == "outside" and stale["focused"] == [], stale
                superseded = run("supersede")
                assert superseded["selected"] == ["a"] and superseded["id"] == "f-z" and superseded["value"] == "20", superseded
                assert superseded["focused"] == [{"id": "f-z", "value": "20"}], superseded
                unmounted = run("unmountRace")
                assert unmounted["selected"] == ["b"] and unmounted["id"] == "outside" and unmounted["focused"] == [], unmounted
                print("Properties focus e2e passed: same-target, stale selection, superseded request, unmount")
            finally:
                browser.close()


if __name__ == "__main__":
    main()
