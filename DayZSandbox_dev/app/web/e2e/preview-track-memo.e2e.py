#!/usr/bin/env python3
'''Standalone Chromium fixture for MapPreviewPanel/Timeline track memoization.'''

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

WEB_DIR = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).resolve().with_name('preview-track-memo.fixture.cjs')
PAGE_URL = 'http://dot-sandbox.test/'


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def build_bundle(tmp_dir):
    if not FIXTURE.is_file():
        raise RuntimeError(f'missing fixture builder: {FIXTURE}')
    esbuild_dir = WEB_DIR / 'node_modules' / 'esbuild'
    if not esbuild_dir.exists():
        raise RuntimeError(f'local esbuild is not installed under {esbuild_dir}')
    node = shutil.which('node')
    if not node:
        raise RuntimeError('node executable was not found on PATH')
    bundle = Path(tmp_dir) / 'preview-real.bundle.js'
    built = subprocess.run(
        [node, str(FIXTURE), str(WEB_DIR), str(bundle)],
        cwd=str(WEB_DIR),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if built.returncode != 0:
        detail = (built.stderr or built.stdout).strip()
        raise RuntimeError(f'fixture bundle build failed with exit {built.returncode}: {detail}')
    if not bundle.is_file():
        raise RuntimeError(f'fixture bundle was not produced at {bundle}')
    return bundle


def load_playwright():
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError('Python Playwright is required to run preview-track-memo.e2e.py') from exc
    return PlaywrightError, sync_playwright


def run_browser(bundle, PlaywrightError, sync_playwright):
    chromium_path = os.environ.get('DSBX_CHROMIUM_PATH', '').strip()
    if chromium_path and not Path(chromium_path).is_file():
        raise RuntimeError(f'DSBX_CHROMIUM_PATH does not point to a file: {chromium_path}')

    launch_kwargs = {'headless': True, 'args': ['--disable-gpu']}
    if chromium_path:
        launch_kwargs['executable_path'] = chromium_path

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(**launch_kwargs)
        except PlaywrightError as exc:
            target = f'DSBX_CHROMIUM_PATH={chromium_path!r}' if chromium_path else "Playwright's default Chromium"
            raise RuntimeError(
                f'Could not launch {target}; a local Chromium/Chrome browser is unavailable. '
                f'Set DSBX_CHROMIUM_PATH to an installed Chrome/Chromium executable. Original error: {exc}'
            ) from exc

        try:
            page = browser.new_page()

            def route_handler(route):
                if route.request.url == PAGE_URL:
                    route.fulfill(
                        status=200,
                        content_type='text/html; charset=utf-8',
                        body='<!doctype html><html><body><div id="root"></div></body></html>',
                    )
                else:
                    route.abort()

            page.route('**/*', route_handler)
            page.goto(PAGE_URL, wait_until='load')
            page.add_script_tag(path=str(bundle))
            page.wait_for_function(
                "() => document.querySelector('.preview-time') !== null && "
                "document.querySelectorAll('.preview-transport button').length >= 3"
            )

            initial = page.evaluate('window.initialCalls')
            require(initial == 3200, f'expected 3200 initial Math.hypot calls, got {initial}')

            time_label = page.locator('.preview-time')
            cursor_before = time_label.inner_text()
            play_pause = page.locator('.preview-transport button').nth(2)
            play_pause.click()
            page.wait_for_function(
                "(initial) => { const el = document.querySelector('.preview-time'); "
                "return el !== null && el.textContent !== initial; }",
                arg=cursor_before,
            )
            play_pause.click()
            page.evaluate(
                '() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))'
            )

            end = page.evaluate('window.hypotCalls')
            cursor = time_label.inner_text()
            cursor_only = end - initial
            require(cursor != cursor_before, 'preview cursor did not advance during playback')
            require(cursor_only == 0, f'expected zero extra Math.hypot calls during cursor-only playback, got {cursor_only}')

            replace_identity_changed = page.evaluate('window.replaceActor()')
            require(replace_identity_changed, 'fresh parsed snapshot did not replace the actor document identity')
            actor_recompute = page.evaluate('window.hypotCalls') - end
            require(actor_recompute == 3200, f'expected 3200 Math.hypot calls after actor replacement, got {actor_recompute}')
            gesture = page.locator('.preview-lane[aria-label="New Actor"] .preview-gesture').inner_text()
            require(gesture == 'Wave', f'expected updated mounted actor gesture Wave, got {gesture!r}')

            span_kept_identity = page.evaluate('window.changeSpan()')
            require(span_kept_identity, 'camera span update unexpectedly replaced the entity array identity')
            span_recompute = page.evaluate('window.hypotCalls') - end - actor_recompute
            require(span_recompute == 3200, f'expected 3200 Math.hypot calls after span update, got {span_recompute}')

            print(
                'preview track memo e2e passed: '
                f'initial={initial}, cursor_only_additional={cursor_only}, cursor={cursor}, '
                f'fresh_parsed_actor_recompute={actor_recompute}, span_same_actor_array_recompute={span_recompute}'
            )
        finally:
            browser.close()


def main():
    PlaywrightError, sync_playwright = load_playwright()
    with tempfile.TemporaryDirectory(prefix='dsbx-preview-track-memo-') as tmp_dir:
        bundle = build_bundle(tmp_dir)
        run_browser(bundle, PlaywrightError, sync_playwright)


if __name__ == '__main__':
    main()
