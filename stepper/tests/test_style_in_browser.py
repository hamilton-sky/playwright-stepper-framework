"""
assert_style against a real chromium, on inline pages with known styles.

Not in the unit suite (it needs a browser): run it with
    pytest stepper/tests/test_style_in_browser.py
BROWSER_EXECUTABLE_PATH points at a chromium Playwright did not download itself.
"""
from __future__ import annotations

import json
import os

import pytest
import pytest_asyncio

from stepper.engine.actions.style import AssertStyleAction
from stepper.engine.interfaces import ExecutionContext, StepConfig

RULES = {"fonts": ["Inter"], "text_sizes": [16, 32], "min_text_size": {"phone": 14, "desktop": 12},
         "spacing_step": 4, "min_side_margin": {"phone": 16, "desktop": 32},
         "control_heights": [36, 44]}


def _html(body: str, css: str = "") -> str:
    return ("<!doctype html><html lang=en><head><meta name=viewport content='width=device-width'><style>"
            "* { margin: 0; padding: 0 } body { font: 16px Inter, sans-serif; padding: 16px }"
            f"h1 {{ font-size: 32px; margin-bottom: 8px }} {css}</style></head>"
            f"<body><h1>Orders</h1><p>Nothing yet</p>{body}</body></html>")


@pytest_asyncio.fixture
async def page():
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=os.environ.get("BROWSER_EXECUTABLE_PATH") or None)
        context = await browser.new_context(viewport={"width": 390, "height": 844},
                                            is_mobile=True, has_touch=True)
        yield await context.new_page()
        await browser.close()


@pytest.fixture
def check(page, tmp_path):
    async def run(html, rules=RULES, **extra):
        path = tmp_path / "style_rules.json"
        path.write_text(json.dumps(rules))
        await page.set_content(html)
        step = StepConfig(action="assert_style", description="d", extra={"rules": str(path), **extra})
        return await AssertStyleAction().execute(page, step, None, ExecutionContext())
    return run


async def test_a_page_that_follows_the_rules_passes(check):
    result = await check(_html(""))
    assert result.status == "passed", result.error


@pytest.mark.parametrize("rule, value, body", [
    ("fonts", "Comic Sans MS", '<p id="bad" style="font-family:\'Comic Sans MS\', Inter">x</p>'),
    ("text_sizes", 18, '<p id="bad" style="font-size:18px">x</p>'),
    ("min_text_size", 13, '<p id="bad" style="font-size:13px">x</p>'),
    ("spacing_step", 10, '<p id="bad" style="margin-top:-10px">x</p>'),
    ("spacing_step", 6, '<div id="bad" style="display:grid;gap:6px"><p>x</p><p>y</p></div>'),
    ("min_side_margin", 4, '<p id="bad" style="margin-left:-12px">x</p>'),
    ("control_heights", 37, '<button id="bad" style="height:37px;border:1px solid;font:inherit">Save</button>'),
    ("text_sizes", 20, '<input id="bad" style="font: 20px Inter; height: 36px; box-sizing: border-box" value="secret">'),
])
async def test_each_broken_page_fails_on_its_rule(check, rule, value, body):
    result = await check(_html(body))
    assert result.status == "failed"
    assert [(v["rule"], v["value"], v["count"]) for v in result.output["violations"]] == [(rule, value, 1)]
    assert "#bad" in result.error and "secret" not in json.dumps(result.output)


@pytest.mark.parametrize("body", [
    # Spacing that follows the screen has no step to be on.
    '<div style="width:101px;margin:0 auto">x</div>', '<div style="margin-left:7%">x</div>',
    # Nobody sees these.
    '<p style="display:none;font-size:9px">x</p>',
    '<details><summary>More</summary><p style="font-size:9px">x</p></details>',
    '<p style="position:absolute;left:-999px;font-size:9px">skip link</p>',
    '<p style="position:absolute;width:1px;height:1px;overflow:hidden;font-size:9px">for a screen reader</p>',
    # A strip that scrolls sideways may run to the edge.
    '<div style="overflow-x:auto;margin:0 -16px"><p style="width:900px">' + "wide " * 60 + "</p></div>",
    # A link in a sentence and a button with no box have no height anyone sees.
    '<p>See <a href="/x">this</a> <button style="border:1px solid transparent;background:none;font:inherit;height:19px">x</button></p>',
    '<svg width="80" height="20"><text y="10" font-size="7">x</text></svg>',
])
async def test_what_is_not_the_pages_style_is_left_alone(check, body):
    result = await check(_html(body))
    assert result.status == "passed", result.error


async def test_ignore_leaves_a_widget_out(check):
    html = _html('<div class="chat"><p style="font-size:9px">x</p></div>')
    assert (await check(html)).status == "failed"
    assert (await check(html, ignore=".chat")).status == "passed"
    assert (await check(html, ignore="[[")).status == "failed"


async def test_a_draft_describes_the_page(check, tmp_path):
    result = await check(_html(""), suggest=True)
    assert result.status == "passed", result.error
    assert json.loads((tmp_path / "style_rules.suggested.json").read_text()) == {
        "fonts": ["Inter"], "text_sizes": [16, 32], "min_text_size": {"phone": 16},
        "spacing_step": 8, "min_side_margin": {"phone": 16}}
