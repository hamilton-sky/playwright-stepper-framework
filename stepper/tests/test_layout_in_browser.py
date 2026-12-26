"""
assert_layout, web_screenshot and --viewport against a real chromium.

Not in the unit suite (it needs a browser): run it with
    pytest stepper/tests/test_layout_in_browser.py
BROWSER_EXECUTABLE_PATH points at a chromium Playwright did not download itself.
The pages are inline, so there is no server and no network.
"""
from __future__ import annotations

import os
import sys

import pytest
import pytest_asyncio

from stepper.engine.actions.basic import WebScreenshotAction
from stepper.engine.actions.measurement import AssertLayoutAction
from stepper.engine.interfaces import ExecutionContext, StepConfig

HEAD = '<meta name="viewport" content="width=device-width,initial-scale=1"><style>body{margin:0;font:16px/1.4 sans-serif}a{display:inline-block;padding:12px}</style>'
GOOD = HEAD + '<nav aria-label="Main"><a href="/a">Alpha</a></nav><main><h1>Plan</h1><p>fine</p></main><style>@media(max-width:767px){nav{display:none}}</style><button aria-expanded="false" style="min-width:44px;min-height:44px">Menu</button>'
WIDE = HEAD + '<nav aria-label="Main"><a href="/a">Alpha</a></nav><main><h1>Plan</h1><div style="width:1600px" data-testid="wide">wide</div></main>'


@pytest_asyncio.fixture
async def make_page():
    from playwright.async_api import async_playwright
    pw = await async_playwright().start()
    browser = await pw.chromium.launch(
        executable_path=os.environ.get("BROWSER_EXECUTABLE_PATH") or None)
    contexts = []

    async def make(viewport=None):
        from stepper.domains.web.viewport import parse_viewport
        ctx = await browser.new_context(**(parse_viewport(viewport).context_kwargs() if viewport else {}))
        contexts.append(ctx)
        return await ctx.new_page()

    yield make
    for c in contexts:
        await c.close()
    await browser.close()
    await pw.stop()


def _step(action, **extra):
    return StepConfig(action=action, description="d", extra=extra)


async def _layout(page, **extra):
    return await AssertLayoutAction().execute(page, _step("assert_layout", **extra), None, ExecutionContext())


async def test_a_good_page_passes_on_desktop_and_phone(make_page):
    for vp in (None, "390x844@mobile"):
        page = await make_page(vp)
        await page.set_content(GOOD)
        result = await _layout(page)
        assert result.status == "passed", result.error


async def test_a_wide_element_fails_on_a_phone_with_its_selector(make_page):
    page = await make_page("390x844@mobile")
    await page.set_content(WIDE)
    result = await _layout(page, checks=["page-hscroll", "offscreen"])
    assert result.status == "failed"
    assert "[page-hscroll] html" in result.error
    assert '[offscreen] [data-testid="wide"]' in result.error


def _page(*navs, footer=""):
    return HEAD + "".join(navs) + f"<main><h1>Plan</h1></main><footer>{footer}</footer>"


MAIN_NAV = '<nav aria-label="Main"><a href="/a">Alpha</a></nav>'


async def test_several_named_menus_are_fine(make_page):
    page = await make_page()
    labelled = '<h2 id="lang">Languages</h2><nav aria-labelledby="lang"><a href="/he">Hebrew</a></nav>'
    await page.set_content(_page(MAIN_NAV, footer=labelled))
    result = await _layout(page, checks=["nav-landmark"])
    assert result.status == "passed", result.error


async def test_menus_with_no_name_or_the_same_name_still_fail(make_page):
    page = await make_page()
    for navs, reason in (
        ((MAIN_NAV, '<nav><a href="/b">Beta</a></nav>'), "needs a name"),
        ((MAIN_NAV, MAIN_NAV), 'both named "Main"'),
        ((), "no <nav> landmark"),
    ):
        await page.set_content(_page(*navs))
        result = await _layout(page, checks=["nav-landmark"])
        assert result.status == "failed" and reason in result.error


async def test_a_footer_menu_on_a_phone_is_not_the_main_menu(make_page):
    page = await make_page("390x844@mobile")
    toggle = '<button aria-expanded="false" style="min-width:44px;min-height:44px">Menu</button>'
    hidden = MAIN_NAV.replace("<a ", '<a style="visibility:hidden" ')
    footer = '<nav aria-label="Languages"><a href="/he">Hebrew</a></nav>'
    await page.set_content(_page(toggle, hidden, footer=footer))
    result = await _layout(page, checks=["nav-landmark", "phone-nav"])
    assert result.status == "passed", result.error
    await page.set_content(_page(toggle, MAIN_NAV, footer=footer))
    result = await _layout(page, checks=["phone-nav"])
    assert result.status == "failed" and "1 main-menu link" in result.error


async def test_ignore_removes_a_subtree_from_the_check(make_page):
    page = await make_page("390x844@mobile")
    await page.set_content(WIDE)
    result = await _layout(page, checks=["offscreen"], ignore=['[data-testid="wide"]'])
    assert result.status == "passed", result.error


async def test_the_viewport_is_the_one_asked_for(make_page):
    page = await make_page("390x844@mobile")
    await page.set_content(GOOD)
    assert await page.evaluate("[innerWidth, innerHeight, matchMedia('(pointer: coarse)').matches]") == [390, 844, True]


async def test_web_screenshot_writes_a_png_of_the_whole_page(make_page, tmp_path):
    page = await make_page("390x844@mobile")
    await page.set_content(HEAD + '<main><h1>Tall</h1><div style="height:3000px">x</div></main>')
    result = await WebScreenshotAction(tmp_path).execute(
        page, _step("web_screenshot", name="tall"), None, ExecutionContext())
    assert result.status == "passed"
    data = (tmp_path / "tall.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    assert width == 390 and height > 3000


def test_viewports_opens_each_size_in_its_own_context(tmp_path):
    """The real command: too wide for a phone, fine on a desktop, so one of two sizes fails."""
    import json
    import subprocess  # nosec B404 - runs this checkout's own CLI
    html = tmp_path / "page.html"
    html.write_text(HEAD + '<main><h1>Plan</h1><div style="width:900px">wide</div></main>', encoding="utf-8")
    flow = tmp_path / "sizes.json"
    flow.write_text(json.dumps({"name": "sizes", "steps": [
        {"action": "navigate", "description": "open", "url": html.as_uri()},
        {"action": "assert_layout", "description": "fits {{screen_size}}", "extra": {"checks": ["page-hscroll"]}}]}))
    ci = tmp_path / "ci.json"
    done = subprocess.run([  # nosec B603 - argv list, no shell; every argument is built here
                           sys.executable, "-m", "stepper", "run", str(flow), "--viewports", "phone,desktop",
                           "--ci", "--ci-output", str(ci)], env={**os.environ, "STEPPER_HOME": str(tmp_path)},
                          capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert done.returncode == 1, done.stderr
    summary = json.loads(ci.read_text(encoding="utf-8"))
    assert [(v["name"], v["failed"]) for v in summary["viewports"]] == [("phone", 1), ("desktop", 0)]
    assert "at 390x844" in next(s["error"] for s in summary["steps"] if s["status"] == "failed")


# ── the rules a flow asks for by name ─────────────────────────────────────────

BOX = "<style>button,input{height:36px;border:1px solid #333;box-sizing:border-box}</style>"
CARD = '<div style="width:200px;height:60px;overflow:hidden"><div style="width:400px;padding-left:180px">{}</div></div>'

PLANTED = [
    ("row-heights", '<div style="display:flex"><input id="a"><button>Save</button><button id="bad" style="height:40px">Go</button></div>'),
    ("row-heights", '<div style="display:flex;align-items:end"><label>Name<br><input id="bad" style="height:30px"></label><button>Save</button><button>Go</button></div>'),
    ("covered-control", '<div style="position:relative"><button id="bad">Export</button><div style="position:absolute;inset:0"></div></div>'),
    ("cut-off-control", CARD.format('<button id="bad" aria-label="Go"><svg width="40" height="16"></svg></button>')),
    ("cut-off-control", '<button id="bad" aria-label="Go" style="width:20px;padding:0;overflow:hidden"><svg style="flex:none;margin-left:10px" width="24" height="16"></svg></button>'),
    ("controls-overlap", '<div style="position:relative;height:40px"><button id="bad" style="position:absolute;width:90px">Left</button><button style="position:absolute;left:60px">Right</button></div>'),
]
FINE = [
    ("row-heights", '<div style="display:flex"><input><button>Save</button><button style="height:20px;border-color:transparent;background:none">x</button></div>'),
    ("row-heights", '<div><button>One</button></div><div><button style="height:50px">Two</button></div>'),
    ("row-heights", '<div style="display:flex"><textarea style="height:90px"></textarea><button>Send</button></div>'),
    ("covered-control", '<button><span>Save</span></button><label style="position:relative">Hi<input type="checkbox"><span style="position:absolute;inset:0"></span></label>'),
    ("covered-control", '<button>Save</button><div style="position:fixed;inset:0 0 auto 0;height:60px">bar</div>'),
    ("cut-off-control", CARD.replace("overflow:hidden", "overflow:auto").format("<button>Reach me</button>")),
    ("cut-off-control", '<div style="height:0;overflow:hidden"><button>In a closed menu</button></div>'),
    ("controls-overlap", '<div style="position:relative;width:200px"><input style="width:200px"><button aria-label="Clear" style="position:absolute;right:4px;top:4px;height:20px">x</button></div>'),
    ("controls-overlap", '<button>One</button><button>Two</button>'),
]


@pytest.mark.parametrize("rule, body", PLANTED)
async def test_each_named_rule_finds_what_is_planted_and_only_when_named(make_page, rule, body):
    page = await make_page("1280x800")
    await page.set_content("<!doctype html>" + BOX + body)
    found = (await _layout(page, checks=[rule])).output["violations"]
    assert [(v["rule"], v["selector"]) for v in found] == [(rule, "#bad")]
    usual = (await _layout(page)).output
    assert rule not in usual["rules"] and rule not in {v["rule"] for v in usual["violations"]}


@pytest.mark.parametrize("rule, body", FINE)
async def test_ordinary_layouts_pass_the_named_rules(make_page, rule, body):
    page = await make_page("1280x800")
    await page.set_content("<!doctype html>" + BOX + body)
    result = await _layout(page, checks=[rule])
    assert result.status == "passed", result.error


async def test_a_control_below_the_screen_is_counted_not_called_fine(make_page):
    page = await make_page("1280x800")
    await page.set_content("<!doctype html>" + BOX + '<div style="height:2000px"></div><button>Far down</button>')
    result = await _layout(page, checks=["covered-control"])
    assert result.status == "passed" and result.output["off_screen"] == 1
