"""
assert_ai_ready against a real chromium and a local server: a healthy page, then one planted problem at a time.

Not in the unit suite (it needs a browser): run it with
    pytest stepper/tests/test_ai_ready_in_browser.py
BROWSER_EXECUTABLE_PATH points at a chromium Playwright did not download itself.
"""
from __future__ import annotations

import json
import os

import pytest
import pytest_asyncio

from stepper.engine.actions.ai_ready import AssertAiReadyAction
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

    async def run(cookie=False, **extra):
        if cookie:
            await tab.context.add_cookies([{"name": "session", "value": "1", "url": base}])
        await tab.goto(base + "/shoes")
        step = StepConfig(action="assert_ai_ready", description="d", extra=extra)
        return await AssertAiReadyAction().execute(tab, step, None, ExecutionContext())

    yield site, run
    await tab.close()


def _rules(result, key="violations"):
    return [p["rule"] for p in result.output[key]]


def _written_by_script(html):
    return f"<div id=app></div><script>app.innerHTML = {json.dumps(html)}</script>"


def _data(**item):
    return f'<script type="application/ld+json">{json.dumps({"@context": "https://schema.org", **item})}</script>'


LATE = "<p>" + "Reviews by our customers arrive a little later than the rest of this page does. " + "</p>"


async def test_a_healthy_page_has_no_problem_and_no_advice(check):
    _, run = check
    result = await run()
    assert result.status == "passed", result.error
    assert result.output["violations"] == result.output["advice"] == []
    assert result.output["text_without_javascript"] == 100
    assert set(result.output["crawlers"].values()) == {"allowed"}


@pytest.mark.parametrize("rule, change", [
    ("page-status", {"status": 500}),
    ("page-status", {"signed_in_only": True}),
    ("crawler-blocked", {"robots": "User-agent: OAI-SearchBot\nDisallow: /\n"}),
    ("crawler-blocked", {"robots": "User-agent: *\nDisallow: /\n"}),
    ("text-needs-javascript", {"body": _written_by_script(BODY)}),
    ("text-needs-javascript", {"body": "<noscript>Please turn JavaScript on.</noscript>" + _written_by_script(BODY)}),
])
async def test_each_planted_problem_is_found_alone(check, rule, change):
    site, run = check
    vars(site).update(change)
    result = await run(cookie=site.signed_in_only)
    assert result.status == "failed" and set(_rules(result)) == {rule}, result.output
    assert _rules(result, "advice") == []
    assert result.output["violations"][0]["fix"] and rule in result.error


@pytest.mark.parametrize("rule, change", [
    ("some-text-needs-javascript", {"body": BODY.replace("</main>", _written_by_script(LATE) + "</main>")}),
    ("main-heading", {"body": BODY.replace("h1>", "h2>")}),
    ("main-heading", {"body": BODY.replace("</main>", "<h1>Hats</h1></main>")}),
    ("heading-order", {"body": BODY.replace("h2>", "h4>")}),
    ("structured-data", {"body": BODY + _data(**{"@type": "Product", "name": "Red winter hat with ears"})}),
    ("structured-data", {"body": BODY + '<script type="application/ld+json">{"@type": </script>'}),
])
async def test_advice_does_not_fail_the_step(check, rule, change):
    site, run = check
    vars(site).update(change)
    result = await run()
    assert result.status == "passed" and _rules(result, "advice") == [rule], result.output


@pytest.mark.parametrize("change", [
    # Blocking the crawlers that collect text for training is no problem.
    {"robots": "User-agent: GPTBot\nUser-agent: ClaudeBot\nDisallow: /\n"},
    # The same text, with markup React and a style sheet put in, and a part that is hidden.
    {"body": BODY.replace("dry in heavy", "dry <!-- -->in <b style='text-transform:uppercase'>heavy</b>")
             + "<p hidden>x</p>"},
    # A closed answer is on the page.
    {"body": BODY + "<details><summary>Can I wash them?</summary>By hand.</details>"
             + _data(**{"@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": "Can I wash them?"}]})},
    {"body": BODY + _data(**{"@graph": [{"@type": "Organization", "name": "Shoes Ltd of London"},
                                        {"@type": ["Product"], "name": "Blue shoes for rain"}]})},
    # A menu, a button and what a person typed are not the main text.
    {"body": BODY.replace("</main>", _written_by_script(
        "<nav>" + LATE + "</nav><button>" + LATE + "</button><textarea>" + LATE + "</textarea>") + "</main>")},
])
async def test_ordinary_pages_are_left_alone(check, change):
    site, run = check
    vars(site).update(change)
    result = await run()
    assert result.status == "passed" and result.output["advice"] == [], result.output


async def test_the_flow_chooses_its_crawlers(check):
    site, run = check
    site.robots = "User-agent: PerplexityBot\nDisallow: /\n"
    assert (await run(crawlers=["OAI-SearchBot"])).status == "passed"
    result = await run(crawlers=["OAI-SearchBot", "PerplexityBot"])
    assert result.output["crawlers"] == {"OAI-SearchBot": "allowed", "PerplexityBot": "blocked"}


async def test_ignore_leaves_out_what_loads_later(check):
    site, run = check
    site.body = BODY.replace("</main>", _written_by_script(f'<div class="reviews">{LATE}</div>') + "</main>")
    assert (await run(ignore=".reviews")).output["text_without_javascript"] == 100
    assert (await run(min_text=90)).status == "failed"


async def test_a_page_with_no_text_is_not_a_pass(check):
    site, run = check
    site.body = "<main><img alt=shoes></main>"
    assert "no main text" in (await run()).error
