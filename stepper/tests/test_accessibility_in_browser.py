"""
assert_accessible against a real chromium, on pages broken on purpose.

Not in the unit suite (it needs a browser): run it with
    pytest stepper/tests/test_accessibility_in_browser.py
BROWSER_EXECUTABLE_PATH points at a chromium Playwright did not download itself.
The pages are inline, so there is no server and no network.
"""
from __future__ import annotations

import os

import pytest
import pytest_asyncio

from stepper.engine.actions.accessibility import AssertAccessibleAction
from stepper.engine.interfaces import ExecutionContext, StepConfig


def _html(body: str, lang: str = ' lang="en"') -> str:
    return f"<!doctype html><html{lang}><head><title>Orders</title></head><body><main><h1>Orders</h1>{body}</main></body></html>"


GOOD = _html('<label for="q">Search</label><input id="q"><img alt="A cat" src="data:,">')


@pytest_asyncio.fixture
async def page():
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=os.environ.get("BROWSER_EXECUTABLE_PATH") or None)
        yield await browser.new_page()
        await browser.close()


async def _check(page, html, **extra):
    await page.set_content(html)
    step = StepConfig(action="assert_accessible", description="d", extra=extra)
    return await AssertAccessibleAction().execute(page, step, None, ExecutionContext())


async def test_a_good_page_passes(page):
    result = await _check(page, GOOD)
    assert result.status == "passed", result.error
    assert result.output["rules_run"] > 30


@pytest.mark.parametrize("rule, html", [
    ("color-contrast", _html('<p id="bad" style="color:#bbb">faint</p>')),
    ("label", _html('<input id="bad">')),
    ("select-name", _html('<select id="bad"><option>1</option></select>')),
    ("image-alt", _html('<img id="bad" src="data:,">')),
    ("button-name", _html('<button id="bad"></button>')),
    ("html-has-lang", _html("", lang="")),
])
async def test_each_broken_page_fails_on_its_rule(page, rule, html):
    result = await _check(page, html)
    assert result.status == "failed"
    assert [v["rule"] for v in result.output["violations"]] == [rule]
    assert ("#bad" if 'id="bad"' in html else "html") in result.error


async def test_checks_skip_and_ignore_narrow_the_run(page):
    html = _html('<div class="ads"><input id="bad"></div>')
    assert (await _check(page, html, checks=["image-alt"])).status == "passed"
    assert (await _check(page, html, skip=["label"])).status == "passed"
    assert (await _check(page, html, ignore=".ads")).status == "passed"
    assert (await _check(page, html, checks=["label"])).status == "failed"


async def test_an_unknown_rule_and_a_bad_selector_fail(page):
    assert "did you mean color-contrast?" in (await _check(page, GOOD, checks=["colour-contrast"])).error
    assert (await _check(page, GOOD, ignore="[[")).status == "failed"


async def test_text_over_a_picture_needs_a_person(page):
    result = await _check(page, _html(
        '<p style="background-image:url(data:image/gif;base64,R0lGODlhAQABAAAAACw=)">Over a photo</p>'))
    assert result.status == "passed", result.error
    assert [r["rule"] for r in result.output["needs_review"]] == ["color-contrast"]


async def test_a_visible_iframe_is_checked_but_not_held_to_page_rules(page):
    frame = '<iframe title="w" class="w" srcdoc="<p>fine</p>{}"></iframe>'
    ok = await _check(page, _html(frame.format("")))
    assert ok.status == "passed", ok.error
    bad = _html(frame.format("<input>"))
    result = await _check(page, bad)
    assert [v["rule"] for v in result.output["violations"]] == ["label"]
    assert "in frame about:srcdoc" in result.error
    assert (await _check(page, bad, ignore=".w")).status == "passed"


async def test_the_page_keeps_its_own_axe_and_module_loader(page):
    html = GOOD.replace("<title>", "<script>window.axe='mine';window.define=()=>{window.took=1};define.amd={}</script><title>")
    assert (await _check(page, html)).status == "passed"
    assert await page.evaluate("[window.axe, window.took ?? null]") == ["mine", None]
