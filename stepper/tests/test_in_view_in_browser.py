"""
assert_visible with in_view, against a real chromium.

Not in the unit suite (it needs a browser): run it with
    pytest stepper/tests/test_in_view_in_browser.py
BROWSER_EXECUTABLE_PATH points at a chromium Playwright did not download itself.
"""
from __future__ import annotations

import os

import pytest
import pytest_asyncio

from stepper.engine.actions.assertions import AssertVisibleAction
from stepper.engine.interfaces import ExecutionContext, StepConfig

PAGE = """<!doctype html><style>* {margin:0} p {height:40px} .tall {height:2000px}</style>
<div id="panel" style="height:200px; overflow:auto">
  <p id="first">first</p><div style="height:800px"></div><p id="last">last</p></div>
<div class="tall" id="tall">tall</div><p id="below">below</p>
<p id="gone" style="display:none">gone</p>"""


class _Found:
    found = True

    def __init__(self, locator):
        self.locator = locator


class _Resolver:
    async def resolve(self, page, element, description, strict=False):
        return _Found(page.locator(element["css"]))


@pytest_asyncio.fixture
async def page():
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=os.environ.get("BROWSER_EXECUTABLE_PATH") or None)
        p = await browser.new_page(viewport={"width": 800, "height": 600})
        await p.set_content(PAGE)
        yield p
        await browser.close()


async def _check(page, css, **extra):
    step = StepConfig(action="assert_visible", description="d", element={"css": css}, extra=extra)
    return await AssertVisibleAction().execute(page, step, _Resolver(), ExecutionContext())


async def test_an_element_in_view_passes(page):
    assert (await _check(page, "#first", in_view=True)).status == "passed"


@pytest.mark.parametrize("css", ["#last", "#below"], ids=["out of a panel", "out of the window"])
async def test_an_element_scrolled_away_fails_only_with_in_view(page, css):
    assert (await _check(page, css)).status == "passed"
    result = await _check(page, css, in_view=True, timeout_s=0.3)
    assert result.status == "failed"
    assert "scrolled out of view: 0%" in result.error


async def test_it_waits_for_a_scroll_to_arrive(page):
    await page.evaluate("setTimeout(() => { document.getElementById('panel').scrollTop = 9999 }, 600)")
    assert (await _check(page, "#last", in_view=True)).status == "passed"


async def test_an_element_taller_than_the_window_needs_a_lower_ratio(page):
    assert (await _check(page, "#tall", in_view=True, timeout_s=0.3)).status == "failed"
    assert (await _check(page, "#tall", in_view=True, min_ratio=0.1)).status == "passed"


async def test_a_hidden_element_is_not_in_view(page):
    assert (await _check(page, "#gone", in_view=True)).status == "failed"


async def test_hidden_and_in_view_together_is_a_configuration_error(page):
    result = await _check(page, "#gone", hidden=True, in_view=True)
    assert result.status == "failed" and "contradict" in result.error
