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
        dev_bundle = Path(directory) / "bundle-dev.js"
        subprocess.run([node, str(FIXTURE), str(WEB), str(dev_bundle), "development"], cwd=WEB, check=True, timeout=120)
        options = {"headless": True}
        chrome = os.environ.get("DSBX_CHROMIUM_PATH")
        if chrome:
            options["executable_path"] = chrome
        with sync_playwright() as pw:
            browser = pw.chromium.launch(**options)
            try:
                def run(scenario, script=bundle):
                    page = browser.new_page()
                    page.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html", body="<!doctype html><button id='outside'>Outside</button><div id='root'></div>") if route.request.url == URL else route.abort())
                    page.goto(URL)
                    page.add_script_tag(path=str(script))
                    page.wait_for_selector("#f-x")
                    page.evaluate(f"window.{scenario}()")
                    page.wait_for_timeout(250)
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
                same_selection = run("sameSelection")
                assert same_selection["selected"] == ["a"] and same_selection["id"] == "f-x" and same_selection["value"] == "10", same_selection
                layout_superseded = run("layoutSupersede")
                assert layout_superseded["selected"] == ["a"] and layout_superseded["id"] == "f-z" and layout_superseded["value"] == "20", layout_superseded
                assert layout_superseded["focused"] == [{"id": "f-z", "value": "20"}], layout_superseded
                deleted = run("deletedBeforeMount")
                assert deleted["selected"] == [] and deleted["id"] == "outside" and deleted["focused"] == [], deleted
                environment = run("environment")
                assert environment["selected"] == ["ambiente"] and environment["id"] == "f-hora" and environment["value"] == "12:00", environment
                returned = run("returnToA")
                assert returned["selected"] == ["a"] and returned["id"] == "outside" and returned["focused"] == [], returned
                duplicate = run("sameIdOutside")
                assert duplicate["selected"] == ["a"] and duplicate["id"] == "f-x" and duplicate["value"] == "10", duplicate
                inside = run("sameIdInsideApp")
                assert inside["selected"] == ["a"] and inside["id"] == "f-x" and inside["value"] == "10", inside
                batched = run("batchedReturnToA")
                assert batched["selected"] == ["a"] and batched["id"] == "outside" and batched["focused"] == [], batched
                reload = run("docReload")
                assert reload["selected"] == ["a"] and reload["id"] == "f-x" and reload["value"] == "10", reload
                strict = run("strictMount", dev_bundle)
                assert strict["selected"] == ["a"] and strict["id"] == "f-x" and strict["value"] == "10", strict
                focus_event = run("focusEventSupersede")
                assert focus_event["selected"] == ["a"] and focus_event["id"] == "f-z" and focus_event["value"] == "20", focus_event
                assert focus_event["focused"][-1] == {"id": "f-z", "value": "20"}, focus_event
                print("Properties focus e2e passed: sixteen real-store cases (one development StrictMode)")
            finally:
                browser.close()


if __name__ == "__main__":
    main()
