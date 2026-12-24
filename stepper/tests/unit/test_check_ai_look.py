"""
check_ai_look: the browser-free half.

The visual signs are found by ai_look_probes.js, exercised on real HTML in
stepper/tests/test_ai_look_in_browser.py. Here: the wording, the score, and that
the step fails only for a limit the flow set or a page it could not read.
"""
from __future__ import annotations

import tomllib
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from stepper.engine.actions.ai_look import SIGNS, CheckAiLookAction, judge, level
from stepper.engine.interfaces import ExecutionContext, StepConfig


def _seen(*texts, **counts):
    return {"viewport": {"width": 1440, "height": 900},
            "signs": {s: {"count": n, "examples": [{"selector": "#a", "text": "Hi"}]} for s, n in counts.items()},
            "text": [{"selector": f"#t{i}", "text": t} for i, t in enumerate(texts or ["Orders"])]}


async def _run(seen, **extra):
    page = MagicMock()
    page.evaluate = AsyncMock(side_effect=seen) if isinstance(seen, Exception) else AsyncMock(return_value=seen)
    step = StepConfig(action="check_ai_look", description="d", extra=extra)
    return await CheckAiLookAction().execute(page, step, None, ExecutionContext())


def test_a_plain_page_scores_nothing():
    assert judge(_seen("Your orders", "Ships on Monday")) == (0, [])


def test_a_sign_counts_from_its_least_and_in_full_when_there_are_many():
    assert judge(_seen(emoji_icons=2))[0] == 0
    assert judge(_seen(emoji_icons=3))[0] == 8
    assert judge(_seen(emoji_icons=6))[0] == 15


def test_every_sign_together_stops_at_100():
    seen = _seen("Lorem ipsum", "John Doe", "Unlock the power", "Seamless", "Supercharge it", "Elevate your day",
                 "Say goodbye to forms", **{s: 99 for s in SIGNS})
    score, signs = judge(seen)
    assert score == 100 and {s["sign"] for s in signs} == set(SIGNS)


@pytest.mark.parametrize("texts, count", [
    (("Unlock the power of data", "Seamless and effortless"), 3),
    (("It's not just a tool, it’s a partner", "In today’s fast-paced world"), 2),
    # One favourite word, used often, is one phrase.
    (("Seamless", "seamlessly", "Seamless sync", "Effortless"), 2),
])
def test_stock_phrases_are_counted_once_each(texts, count):
    (sign,) = judge(_seen(*texts))[1]
    assert (sign["sign"], sign["count"]) == ("stock_phrases", count)


@pytest.mark.parametrize("text", ["Unlock the door", "Unlock phone", "Not just a list", "John Donne", "Acme"])
def test_ordinary_wording_is_not_a_sign(text):
    assert judge(_seen(text)) == (0, [])


@pytest.mark.parametrize("score, name", [(0, "few signs"), (24, "few signs"), (25, "some signs"),
                                         (49, "some signs"), (50, "many signs")])
def test_a_score_has_a_level(score, name):
    assert level(score) == name


async def test_without_a_limit_it_only_reports():
    result = await _run(_seen(side_border=9, purple_gradient=9, gradient_text=9, emoji_icons=9))
    assert result.status == "passed"
    assert result.output["score"] == 60 and result.output["level"] == "many signs"


async def test_above_the_limit_it_fails_and_says_why():
    result = await _run(_seen(side_border=1), max_score=5)
    assert result.status == "failed"
    assert "+8 [side_border]" in result.error and "#a" in result.error and "allows is 5" in result.error


async def test_on_the_limit_it_passes():
    assert (await _run(_seen(side_border=1), max_score=8)).status == "passed"


@pytest.mark.parametrize("limit", [-1, 101, "40", True])
async def test_a_limit_that_is_not_a_score_is_refused(limit):
    assert "0 to 100" in (await _run(_seen(), max_score=limit)).error


async def test_a_page_that_was_not_read_is_never_a_pass():
    assert (await _run(RuntimeError("gone\nstack"))).error == "check_ai_look: the page could not be read: gone"
    assert "no text" in (await _run({**_seen(), "text": []})).error


def test_the_wheel_carries_the_scripts():
    root = Path(__file__).resolve().parents[3]
    data = tomllib.loads((root / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]["*"]
    assert {"ai_look_probes.js", "probe_helpers.js"} <= set(data)
