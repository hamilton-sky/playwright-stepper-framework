"""
assert_ai_ready: the browser-free half.

What the page holds is read by ai_ready_probes.js, exercised on a real server in
stepper/tests/test_ai_ready_in_browser.py. Here: how text is compared, what
structured data may claim, the settings, and that nothing unchecked passes.
"""
from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from stepper.engine.actions.ai_ready import (
    ADVISES, FAILS, AssertAiReadyAction, _crawlers_rule, _data_problems, _key, text_found,
)
from stepper.engine.interfaces import ExecutionContext, StepConfig
from stepper.engine.transport import TransportResponse

PAGE = "https://shop.example/shoes"
TEXT = "These shoes keep your feet dry in heavy rain."


def _block(text, selector="main > p"):
    return {"selector": selector, "text": text}


class _Server:
    def __init__(self, status=200, error=None):
        self.status, self.error = status, error

    def send(self, method, url, headers, body, timeout):
        if self.error:
            raise self.error
        return TransportResponse(404 if url.endswith("robots.txt") else self.status, f"<p>{TEXT}</p>".encode())


async def _run(server=None, url=PAGE, error=None, blocks=None, **extra):
    seen = {"url": url, "status": 200, "user_agent": "Browser/1", "root": "main", "text": TEXT, "data": [],
            "blocks": [_block(TEXT)] if blocks is None else blocks,
            "headings": [{"selector": "h1", "text": "Shoes", "level": 1}]}
    page = MagicMock(url=url)
    page.evaluate = AsyncMock(side_effect=error, return_value=seen)
    step = StepConfig(action="assert_ai_ready", description="d", extra=extra)
    return await AssertAiReadyAction(server or _Server()).execute(page, step, None, ExecutionContext())


@pytest.mark.parametrize("shown, source, percent", [
    (TEXT, "THESE shoes  keep your<feet dry in heavy rain", 100),
    ("שלום לכולם", "שלום לכולם", 100), ("雨の日の青い靴", "x雨の日の青い靴x", 100),
    ("Price today: 40 euro for one pair of blue shoes", "Price today: 39 euro for one pair of blue shoes", 57),
    (TEXT, "Loading", 0),
])
def test_how_much_of_the_text_is_there(shown, source, percent):
    assert text_found([_block(shown)], source)[0] == percent


def test_long_blocks_weigh_more_and_the_longest_missing_comes_first():
    percent, missing = text_found([_block("a" * 90), _block("b" * 4), _block("c" * 6)], "a" * 90)
    assert percent == 90 and [b["text"][0] for b in missing] == ["c", "b"]


@pytest.mark.parametrize("item, words", [
    ({"@type": "NewsArticle", "headline": "Rain &amp; shoes: these shoes keep your feet dry"}, None),
    ({"@type": "Article", "headline": "Ten hats for the summer holiday"}, "does not show its headline"),
    ({"@type": "Recipe", "name": "Apple pie"}, "does not show its name"),
    ({"@type": "FAQPage", "mainEntity": {"@type": "Question", "name": "Who are you?"}}, "does not show its question"),
    # Who runs the site is often not written on each page.
    ({"@type": "Organization", "name": "Apple pie"}, None),
    ({"name": "Apple pie"}, "no @type"), ({"@graph": [{"name": "x"}]}, "no @type"),
    ({"@type": "Product", "@context": "https://example.com"}, "schema.org"),
])
def test_structured_data(item, words):
    found = _data_problems(json.dumps({"@context": "https://schema.org", **item}), _key(f"Rain & shoes: {TEXT}"))
    assert (found == []) if words is None else (len(found) == 1 and words in found[0][1]), found


@pytest.mark.parametrize("raw, words", [("{", "not valid JSON"), ("", "not valid JSON"), ('["a"]', "describes nothing"),
                                        pytest.param("[" * 100_000, "not valid JSON", id="very deep")])
def test_broken_structured_data(raw, words):
    assert words in _data_problems(raw, "")[0][1]


def test_a_crawler_nobody_knows_is_a_warning():
    assert "OpenAI-Bot" in _crawlers_rule(["oai-searchbot", "OpenAI-Bot"])
    assert _crawlers_rule(["oai-searchbot", "GPTBot"]) is None


@pytest.mark.parametrize("extra, words", [
    ({"skip": ["main_heading"]}, "did you mean 'main-heading'"), ({"skip": list(FAILS)}, "never fail"),
    ({"skip": "main-heading"}, "must be a list"), ({"crawlers": []}, "at least one"),
    ({"crawlers": "GPTBot"}, "must be a list"), ({"min_text": 0}, "1 to 100"), ({"min_text": True}, "1 to 100")])
async def test_a_setting_that_makes_no_sense_is_refused(extra, words):
    result = await _run(**extra)
    assert result.status == "failed" and words in result.error and not result.output


async def test_what_could_not_be_checked_is_never_a_pass():
    assert "no http(s) address" in (await _run(url="about:blank")).error
    assert (await _run(error=RuntimeError("gone\nstack"))).error == "assert_ai_ready: the page could not be read: gone"
    assert "gave no answer" in (await _run(_Server(error=TimeoutError("slow")))).error
    assert "no main text" in (await _run(blocks=[_block(" * ")])).error


async def test_leaving_out_the_status_does_not_hide_that_the_text_was_not_compared():
    result = await _run(_Server(403), skip=["page-status"])
    assert result.status == "failed" and "could not be compared" in result.error and not result.output
    assert (await _run(_Server(403), skip=["page-status", "text-needs-javascript"])).status == "passed"


def test_every_rule_is_explained_to_the_reader():
    assert all(re.search(rf"\n +{rule} ", AssertAiReadyAction.__doc__) for rule in (*FAILS, *ADVISES))


def test_the_wheel_carries_the_script():
    root = Path(__file__).resolve().parents[3]
    data = tomllib.loads((root / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]["*"]
    assert "ai_ready_probes.js" in data
