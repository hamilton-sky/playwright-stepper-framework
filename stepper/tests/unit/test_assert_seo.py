"""
assert_seo: the browser-free half.

What the page holds is read by seo_probes.js, exercised on a real server in
stepper/tests/test_seo_in_browser.py. Here: the canonical link against an
address, the settings, and that a page nobody could check never passes.
"""
from __future__ import annotations

import re
import tomllib
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from stepper.engine.actions.seo import ADVISES, FAILS, AssertSeoAction, _header_hides
from stepper.engine.interfaces import ExecutionContext, StepConfig
from stepper.engine.transport import TransportResponse

PAGE = "https://test.shop.example/shoes"


def _seen(canonical=PAGE, **more):
    return {"url": PAGE, "status": 200, "user_agent": "Browser/1", "title": "Shoes", "description": "Dry feet.",
            "robots": [], "languages": [], "links": [],
            "canonicals": [{"href": canonical, "url": canonical, "in_head": True}], **more}


class _Server:
    def __init__(self, error=None):
        self.sent, self.error = [], error

    def send(self, method, url, headers, body, timeout):
        self.sent.append((url, headers, timeout))
        if self.error:
            raise self.error
        return TransportResponse(404 if url.endswith("robots.txt") else 200, b"<p>Shoes</p>")


async def _run(seen=None, url=PAGE, server=None, **extra):
    page = MagicMock(url=url)
    seen = seen if seen is not None else _seen()
    page.evaluate = AsyncMock(side_effect=seen) if isinstance(seen, Exception) else AsyncMock(return_value=seen)
    step = StepConfig(action="assert_seo", description="d", extra=extra)
    return await AssertSeoAction(server or _Server()).execute(page, step, None, ExecutionContext())


@pytest.mark.parametrize("canonical, site, words", [
    (PAGE, None, None), (PAGE + "/", None, None), (PAGE + "?a=1", None, None),
    # A test copy may name the public address. Only `site` says which one that is.
    ("https://shop.example/shoes", None, None),
    ("https://shop.example/shoes", "https://shop.example", None),
    ("https://shop.example/shoes", "https://www.shop.example/", "not on https://www.shop.example"),
    (PAGE, "https://shop.example", "not on https://shop.example"),
    ("http://localhost:3000/shoes", None, "developer's own computer"),
    ("https://shop.example/hats", None, "names another page"),
    ("mailto:a@b.example", None, "no usable address"),
])
async def test_the_canonical_link(canonical, site, words):
    result = await _run(_seen(canonical), **({"site": site} if site else {}))
    if words is None:
        assert result.status == "passed", result.error
    else:
        assert [p["rule"] for p in result.output["violations"]] == ["canonical"] and words in result.error


async def test_a_canonical_link_outside_the_head_does_not_count():
    result = await _run(_seen(canonicals=[{"href": PAGE, "url": PAGE, "in_head": False}]))
    assert "outside the <head>" in result.error


@pytest.mark.parametrize("value, hides", [
    ("noindex", True), ("nofollow, NOINDEX", True), ("none", True), ("Googlebot: noindex", True),
    ("bingbot: noindex", False), ("max-snippet: 20, noindex", True), ("index", False),
    ("unavailable_after: 25 Jun 2030 15:00:00 PST", False)])
def test_a_robots_header(value, hides):
    assert _header_hides(value) is hides


@pytest.mark.parametrize("extra, words", [
    ({"skip": ["cannonical"]}, "did you mean 'canonical'"), ({"skip": list(FAILS)}, "never fail"),
    ({"skip": "title"}, "must be a list"), ({"site": "shop.example"}, "https://www.example.com"),
    ({"site": "https://shop.example/en"}, "https://www.example.com")])
async def test_a_setting_that_makes_no_sense_is_refused(extra, words):
    result = await _run(**extra)
    assert result.status == "failed" and words in result.error and not result.output


async def test_what_could_not_be_checked_is_never_a_pass():
    assert "no http(s) address" in (await _run(url="file:///tmp/a.html")).error
    assert (await _run(RuntimeError("gone\nstack"))).error == "assert_seo: the page could not be read: gone"
    result = await _run(server=_Server(OSError("refused")))
    assert result.status == "failed" and "gave no answer" in result.error and not result.output


async def test_it_asks_as_the_browser_and_never_as_a_crawler():
    server = _Server()
    await _run(_seen(url=PAGE + "#sizes"), server=server, timeout_s=3)
    assert {url for url, _, _ in server.sent} == {PAGE, "https://test.shop.example/robots.txt"}
    assert all(h["User-Agent"] == "Browser/1" and "Cookie" not in h and t == 3 for _, h, t in server.sent)


def test_every_rule_is_explained_to_the_reader():
    assert all(re.search(rf"\n +{rule} ", AssertSeoAction.__doc__) for rule in (*FAILS, *ADVISES))


def test_the_wheel_carries_the_script():
    root = Path(__file__).resolve().parents[3]
    data = tomllib.loads((root / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]["*"]
    assert "seo_probes.js" in data
