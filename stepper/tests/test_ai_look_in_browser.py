"""
check_ai_look against a real chromium, on inline pages with known signs.

Not in the unit suite (it needs a browser): run it with
    pytest stepper/tests/test_ai_look_in_browser.py
BROWSER_EXECUTABLE_PATH points at a chromium Playwright did not download itself.
"""
from __future__ import annotations

import json
import os

import pytest
import pytest_asyncio

from stepper.engine.actions.ai_look import CheckAiLookAction
from stepper.engine.interfaces import ExecutionContext, StepConfig


@pytest_asyncio.fixture
async def check():
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=os.environ.get("BROWSER_EXECUTABLE_PATH") or None)
        page = await browser.new_page(viewport={"width": 1440, "height": 900})

        async def run(body, **extra):
            await page.set_content("<!doctype html><html lang=en><body style='font:16px sans-serif'>"
                                   f"<h1>Orders</h1><p>Nothing yet</p>{body}</body></html>")
            step = StepConfig(action="check_ai_look", description="d", extra=extra)
            result = await CheckAiLookAction().execute(page, step, None, ExecutionContext())
            assert result.status == "passed", result.error
            return {s["sign"]: s["count"] for s in result.output["signs"]}, result

        yield run
        await browser.close()


def _card(icon):
    return (f'<div style="border:1px solid #ccc;border-radius:12px">{icon}'
            "<h3>Fast</h3><p>It is quick.</p></div>")


SVG = '<svg width="24" height="24"><circle r="9"/></svg>'


@pytest.mark.parametrize("sign, count, body", [
    ("side_border", 1, '<div style="border-left:3px solid #c9b4ff;border-radius:12px;padding:9px">Summary</div>'),
    ("side_border", 1, '<div style="border:1px solid #333;border-right:4px solid oklch(0.7 0.2 150);border-radius:8px;padding:9px">x</div>'),
    # The same line along the top, and drawn four other ways.
    ("side_border", 1, '<div style="border-top:4px solid #63f;border-radius:12px;height:90px">x</div>'),
    ("side_border", 1, '<div style="box-shadow:inset 0 4px 0 #8fb3ff,0 1px 2px #0003;border:1px solid #333;border-radius:22px;height:90px">x</div>'),
    ("side_border", 1, '<div style="box-shadow:inset 3px 0 0 #8fb3ff;border-radius:22px;padding:9px">x</div>'),
    ("side_border", 1, '<style>#g::before{content:"";position:absolute;top:0;left:0;right:0;height:4px;background:linear-gradient(90deg,#0ea5e9,#22c55e)}</style>'
                       '<div id="g" style="position:relative;overflow:hidden;border-radius:12px;height:90px">x</div>'),
    ("side_border", 1, '<div style="overflow:hidden;border-radius:12px;height:90px"><div style="height:4px;background:#22c55e"></div>x</div>'),
    ("gradient_text", 1, '<h2 style="background:linear-gradient(90deg,#f00,#fa0);-webkit-background-clip:text;color:transparent">Big</h2>'),
    ("purple_gradient", 1, '<section style="height:200px;background:linear-gradient(#6366f1,#ec4899)">x</section>'),
    ("purple_gradient", 1, '<style>#g::before{content:"";position:absolute;inset:0;background:radial-gradient(#8b5cf6,transparent)}</style><div id="g">x</div>'),
    ("emoji_icons", 3, "<h2>🚀 Launch</h2><button>✨ Create</button><span>⚡️</span>"),
    ("icon_card_grid", 1, f"<div>{_card(SVG) * 3}</div>"),
    ("icon_card_grid", 1, f"<ul>{('<li>' + _card(SVG) + '</li>') * 3}</ul>"),
    ("small_capital_labels", 3, '<p style="font-size:12px;letter-spacing:.1em;text-transform:uppercase">Four parts</p>' * 3),
    ("glow", 3, '<div style="box-shadow:0 0 40px rgba(120,80,255,.5)">x</div>' * 3),
    ("stock_phrases", 2, "<p>Unlock the <b>seamless</b> way</p>"),
    ("placeholder_text", 1, "<p>Lorem ipsum dolor</p>"),
])
async def test_each_sign_is_found(check, sign, count, body):
    signs, _ = await check(body)
    assert signs == {sign: count}


@pytest.mark.parametrize("body", [
    # A quote bar, an even border, a grey side border, a square box, a spinner.
    '<blockquote style="border-left:3px solid #63f">Said someone</blockquote>',
    '<div style="border:3px solid #63f;border-radius:9px">x</div>',
    '<div style="border-left:3px solid #ccc;border-radius:9px">x</div>',
    '<div style="width:20px;height:20px;border-left:3px solid #63f;border-radius:50%">.</div>',
    # A selected tab, a grey top line, a square card, an inner glow, a progress bar inside a card.
    '<button style="height:40px;width:120px;border:0;border-bottom:3px solid #63f;border-radius:6px">Steps</button>',
    '<div style="box-shadow:inset 0 4px 0 #ccc;border-radius:12px;height:90px">x</div>',
    '<div style="box-shadow:inset 0 4px 0 #63f;height:90px">x</div>',
    '<div style="box-shadow:inset 0 4px 12px #63f;border-radius:12px;height:90px">x</div>',
    '<div style="border-radius:12px;height:90px;padding:16px"><div style="height:6px;background:#22c55e"></div>x</div>',
    # Three cards whose only icon is on a button.
    "<div>" + _card("").replace("</div>", f"<button>{SVG}</button></div>") * 3 + "</div>",
    # A blue gradient, a dark navy one, a flat purple.
    '<div style="height:90px;background:linear-gradient(#0ea5e9,#0369a1)">x</div>',
    '<div style="height:90px;background:linear-gradient(#0a0d20,#121731)">x</div>',
    '<div style="height:90px;background:#6366f1">x</div>',
    # Flags are a language menu, and these are not emoji.
    "<ul><li>🇬🇧 English</li><li>🇮🇱 Hebrew</li><li>🇫🇷 French</li></ul>", "<p>© 2026</p><p>→</p><p>3</p>",
    '<div style="box-shadow:0 4px 40px rgba(0,0,0,.4)">x</div>' * 6,
    f"<div>{_card('') * 3}</div>", f"<div>{_card(SVG) * 2}</div>",
    "<table><tr>" + '<th style="font-size:12px;letter-spacing:1px;text-transform:uppercase">Name</th>' * 6 + "</tr></table>",
    '<p style="display:none">Lorem ipsum</p>',
    "<details><summary>More</summary><p>Lorem ipsum</p></details>",
])
async def test_ordinary_design_is_left_alone(check, body):
    signs, result = await check(body)
    assert signs == {}, result.output


async def test_ignore_leaves_out_what_users_wrote(check):
    body = '<div class="post"><p>Lorem ipsum</p></div>'
    assert (await check(body))[0] and not (await check(body, ignore=".post"))[0]


async def test_what_a_person_typed_is_not_reported(check):
    _, result = await check('<input style="border:0;border-left:3px solid #63f;border-radius:9px;padding:9px" value="secret">')
    assert result.output["signs"] and "secret" not in json.dumps(result.output)
