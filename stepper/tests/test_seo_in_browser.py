"""
assert_seo against a real chromium and a local server: a healthy page, then one planted problem at a time.

Not in the unit suite (it needs a browser): run it with
    pytest stepper/tests/test_seo_in_browser.py
BROWSER_EXECUTABLE_PATH points at a chromium Playwright did not download itself.
"""
from __future__ import annotations

import json
import os

import pytest
import pytest_asyncio

from stepper.engine.actions.seo import AssertSeoAction
from stepper.engine.interfaces import ExecutionContext, StepConfig
from stepper.tests.readiness_site import BODY, HEAD, serve


@pytest_asyncio.fixture(scope="module")
async def opened():
    from playwright.async_api import async_playwright
    site, server, base = serve()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=os.environ.get("BROWSER_EXECUTABLE_PATH") or None)
        yield site, base, browser
        await browser.close()
    server.shutdown()
    server.server_close()


@pytest_asyncio.fixture
async def check(opened):
    site, base, browser = opened
    site.reset()
    tab = await browser.new_page()

    async def run(path="/shoes", context=None, cookie=False, **extra):
        if cookie:
            await tab.context.add_cookies([{"name": "session", "value": "1", "url": base}])
        await tab.goto(base + path)
        step = StepConfig(action="assert_seo", description="d", extra=extra)
        return await AssertSeoAction().execute(tab, step, None, context or ExecutionContext())

    yield site, run
    await tab.close()


def _rules(result, key="violations"):
    return [p["rule"] for p in result.output[key]]


async def test_a_healthy_page_has_no_problem_and_no_advice(check):
    _, run = check
    result = await run("/shoes?utm_source=mail")
    assert result.status == "passed", result.error
    assert result.output["violations"] == result.output["advice"] == []


@pytest.mark.parametrize("rule, change", [
    ("page-status", {"status": 404}),
    ("page-status", {"signed_in_only": True}),
    ("hidden-from-search", {"head": HEAD + '<meta name="ROBOTS" content="NoIndex, follow">'}),
    ("hidden-from-search", {"head": HEAD + '<meta name="googlebot" content="none">'}),
    # Taken away by JavaScript, which Google may never run on a page that says noindex.
    ("hidden-from-search", {"head": HEAD + '<meta name="robots" content="noindex">'
                                           '<script>document.querySelector("[name=robots]").remove()</script>'}),
    ("hidden-from-search", {"headers": [("X-Robots-Tag", "noindex"), ("X-Robots-Tag", "otherbot: nofollow")]}),
    ("hidden-from-search", {"robots": "User-agent: *\nDisallow: /sh*s$\n"}),
    ("title", {"head": HEAD.replace("Blue shoes for rain", " ")}),
    ("canonical", {"head": HEAD.replace("canonical", "other")}),
    ("canonical", {"head": HEAD.replace("{base}/shoes", "{base}/")}),
    ("canonical", {"head": HEAD + '<link rel="canonical" href="{base}/hats">'}),
    ("robots-txt", {"robots": "User-agent: *\nDissallow: /cart\n"}),
    ("robots-txt", {"robots_status": 503}),
    ("robots-txt", {"robots": "<!doctype html><title>Shop</title>"}),
    ("links", {"body": BODY + '<a href="javascript:void(0)">Hats</a>'}),
    ("links", {"body": BODY + '<a style="cursor:pointer">Hats</a>'}),
])
async def test_each_planted_problem_is_found_alone(check, rule, change):
    site, run = check
    vars(site).update(change)
    result = await run(cookie=site.signed_in_only)
    assert result.status == "failed" and set(_rules(result)) == {rule}, result.output
    assert _rules(result, "advice") == []
    assert result.output["violations"][0]["fix"] and rule in result.error


@pytest.mark.parametrize("rule, change", [
    ("description", {"head": HEAD.replace("description", "other")}),
    ("title-length", {"head": HEAD.replace("rain", "rain, " + "wind and snow " * 5)}),
    ("language-links", {"head": HEAD + '<link rel="alternate" hreflang="en-uk" href="{base}/shoes">'}),
    ("language-links", {"head": HEAD + '<link rel="alternate" hreflang="de" href="{base}/schuhe">'}),
    ("language-links", {"head": HEAD + '<link rel="alternate" hreflang="en" href="/shoes">'}),
])
async def test_advice_does_not_fail_the_step(check, rule, change):
    site, run = check
    vars(site).update(change)
    result = await run()
    assert result.status == "passed" and _rules(result, "advice") == [rule]


@pytest.mark.parametrize("change", [
    {"body": BODY + '<a>Hats</a><a id="top"></a><a role="button">Menu</a><a href="#sizes">Sizes</a>'
                    '<a style="display:none" href="javascript:void(0)">Hidden</a>'},
    {"robots_status": 404, "robots": "<!doctype html>"},
    {"robots": "User-agent: *\nCrawl-delay: 5\nContent-Signal: search=yes\nDisallow:\n"},
    {"robots": "User-agent: *\nDisallow: /\n\nUser-agent: Googlebot\nAllow: /\n"},
    {"headers": [("X-Robots-Tag", "otherbot: noindex"), ("X-Robots-Tag", "max-snippet: 20")]},
    {"head": HEAD.replace("<link ", "<x ").replace("canonical", "x"),
     "headers": [("Link", '</a.css>; rel=preload, </shoes>; rel="canonical"')]},
    {"head": HEAD + '<link rel="alternate" hreflang="x-default" href="{base}/shoes">'
                    '<link rel="alternate" hreflang="pt-BR" href="{base}/sapatos">'},
])
async def test_ordinary_pages_are_left_alone(check, change):
    site, run = check
    vars(site).update(change)
    result = await run()
    assert result.status == "passed" and result.output["advice"] == [], result.output


async def test_a_title_two_pages_share_is_advice_on_the_second(check):
    site, run = check
    site.head = HEAD.replace("{base}/shoes", "{base}/hats")
    context = ExecutionContext()
    assert _rules(await run("/hats", context), "advice") == []
    site.head = HEAD
    assert _rules(await run("/shoes", context), "advice") == ["title-repeated"]
    assert _rules(await run("/shoes?size=40", context), "advice") == ["title-repeated"]


async def test_a_test_site_hidden_on_purpose_can_say_so(check):
    site, run = check
    site.robots = "User-agent: *\nDisallow: /\n"
    assert (await run(skip=["hidden-from-search"])).status == "passed"


async def test_ignore_leaves_out_a_part_of_the_page(check):
    site, run = check
    site.body += '<div class="chat"><a href="javascript:void(0)">Chat</a></div>'
    assert (await run(ignore=".chat")).status == "passed"


async def test_a_secret_in_an_address_is_not_reported(check):
    site, run = check
    site.signed_in_only = True
    result = await run("/shoes?token=hunter2", cookie=True)
    assert "login" in result.error
    assert "hunter2" not in json.dumps(result.output) + result.error and "secret" not in result.error
