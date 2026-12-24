"""
assert_accessible: the browser-free half.

axe-core itself runs in a page, so its rules are exercised against real HTML in
stepper/tests/test_accessibility_in_browser.py. Here: options reach axe, every
violation is named, undecided items do not fail, and a check that did not happen
is never a pass.
"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from stepper.engine.actions import accessibility
from stepper.engine.actions.accessibility import (AXE_VERSION, AssertAccessibleAction,
                                                  format_accessibility, level_tags)
from stepper.engine.actions.factory import build_default_registry
from stepper.engine.interfaces import ExecutionContext, StepConfig

VENDOR = Path(accessibility.__file__).parent / "vendor" / "axe-core"


def _violation(**kw):
    return {"rule": "color-contrast", "impact": "serious", "help": "h", "help_url": "https://x/cc",
            "selector": "#low", "detail": "contrast of 1.91, expected 4.5:1", **kw}


def _report(violations=(), needs_review=(), rules_run=50):
    return {"violations": list(violations), "needs_review": list(needs_review),
            "rules_run": rules_run, "viewport": {"width": 390, "height": 844}}


def _frame(report=None, error=None, counts=True, url="https://embed.example/w?token=abc", children=()):
    frame = MagicMock(url=url, child_frames=list(children))
    frame.name = "f"
    frame.is_detached.return_value = False
    frame.evaluate = AsyncMock(side_effect=error) if error else AsyncMock(return_value=report)
    frame.frame_element = AsyncMock(return_value=MagicMock(evaluate=AsyncMock(return_value=counts)))
    return frame


def _page(report=None, error=None, frames=()):
    page = MagicMock()
    page.evaluate = AsyncMock(side_effect=error) if error else AsyncMock(return_value=report)
    page.main_frame.child_frames = list(frames)
    return page


async def _run(page, **extra):
    step = StepConfig(action="assert_accessible", description="d", extra=extra)
    return await AssertAccessibleAction().execute(page, step, None, ExecutionContext())


def _opts(target) -> dict:
    return json.loads(re.search(r"const opts = (\{.*\});\n", target.evaluate.call_args.args[0]).group(1))


async def test_a_clean_page_passes_and_says_what_it_was_held_to():
    result = await _run(_page(_report()))
    assert result.status == "passed"
    assert result.output["standard"] == "WCAG 2.2 AA" and result.output["rules_run"] == 50


async def test_every_violation_is_listed():
    result = await _run(_page(_report([_violation(), _violation(rule="label", selector="#q")])))
    assert result.status == "failed"
    assert "2 violation(s) at 390x844" in result.error
    assert "[color-contrast] serious: #low — contrast of 1.91" in result.error
    assert "[label] serious: #q" in result.error


async def test_undecided_items_are_reported_and_do_not_fail():
    result = await _run(_page(_report(needs_review=[_violation()])))
    assert result.status == "passed"
    assert result.output["needs_review"] == [_violation()]


async def test_options_reach_axe():
    page = _page(_report())
    await _run(page, level="a", skip=["label"], ignore=".ads")
    assert _opts(page) == {"tags": ["wcag2a", "wcag21a", "wcag22a"], "checks": None,
                           "skip": ["label"], "ignore": [".ads"]}


def test_a_level_includes_the_ones_before_it():
    assert set(level_tags("A")) < set(level_tags("AA")) < set(level_tags("AAA"))
    assert "wcag22aa" in level_tags("AA")


@pytest.mark.parametrize("extra", [
    {"level": "B"}, {"checks": []}, {"checks": "label"}, {"skip": "label"},
    {"checks": ["label"], "skip": ["label"]},
])
async def test_a_bad_option_fails_before_the_page_is_touched(extra):
    page = _page(_report())
    assert (await _run(page, **extra)).status == "failed"
    page.evaluate.assert_not_called()


async def test_an_unknown_rule_fails_with_a_suggestion():
    page = _page({"unknown": ["colour-contrast"], "known": ["color-contrast", "label"]})
    result = await _run(page, checks=["colour-contrast"])
    assert result.status == "failed" and "did you mean color-contrast?" in result.error


@pytest.mark.parametrize("page", [
    _page(error=RuntimeError("Execution context was destroyed\nstack")), _page(_report(rules_run=0))])
async def test_a_check_that_did_not_happen_is_a_failure(page):
    assert (await _run(page)).status == "failed"


async def test_a_page_that_never_answers_fails_in_time():
    page = _page(_report())

    async def hang(*_):
        await asyncio.sleep(60)
    page.evaluate = hang
    result = await _run(page, timeout_s=0.01)
    assert result.status == "failed" and "could not be checked" in result.error


async def test_a_violation_inside_a_nested_frame_fails_and_names_the_frame():
    inner = _frame(_report([_violation()]), url="https://inner.example/")
    outer = _frame(_report(), children=[inner])
    result = await _run(_page(_report(), frames=[outer]))
    assert result.status == "failed" and "(in frame https://inner.example/)" in result.error
    assert "document-title" in _opts(outer)["skip"]     # a widget needs no page title


async def test_a_hidden_or_ignored_frame_is_not_checked():
    frame = _frame(_report([_violation()]), counts=False)
    assert (await _run(_page(_report(), frames=[frame]))).status == "passed"
    frame.evaluate.assert_not_called()


async def test_a_frame_that_cannot_be_checked_is_reported_without_its_query():
    result = await _run(_page(_report(), frames=[_frame(error=RuntimeError("blocked"))]))
    assert result.status == "passed"
    item, = result.output["needs_review"]
    assert item["rule"] == "frame-not-checked" and item["frame"] == "https://embed.example/w"


async def test_page_only_checks_leave_frames_alone():
    frame = _frame(_report())
    await _run(_page(_report(), frames=[frame]), checks=["document-title"])
    frame.evaluate.assert_not_called()


def test_format_names_rule_element_reason_and_help():
    out = format_accessibility([_violation(selector="#a")])
    assert out.splitlines()[0] == "assert_accessible: 1 violation(s)"
    assert "#a" in out and out.endswith("(https://x/cc)")


def test_it_is_registered_read_only_and_never_takes_an_element():
    action = build_default_registry().create("assert_accessible")
    assert action.read_only and action.domain == "web" and "element" not in action.fields


def test_the_book_params_validate_a_flow():
    from stepper.agent_api import validate_flow

    def flow(extra):
        return {"name": "n", "steps": [{"action": "assert_accessible", "domain": "web",
                                        "description": "d", "extra": extra}]}
    assert validate_flow(flow({"level": "aa", "skip": ["label"]}))["ok"]
    for extra in ({"level": "B"}, {"checks": []}, {"timeout_s": 0}, {"rules": ["label"]}):
        assert not validate_flow(flow(extra))["ok"], extra


def test_the_vendored_axe_is_the_stated_version_and_ships_with_its_licenses():
    head = (VENDOR / "axe.min.js").read_text(encoding="utf-8")[:600]
    assert head.startswith(f"/*! axe v{AXE_VERSION}") and "Mozilla Public" in head
    assert (VENDOR / "LICENSE").is_file() and (VENDOR / "LICENSE-3RD-PARTY.txt").is_file()
    assert f"axe-core {AXE_VERSION}" in (VENDOR / "README.md").read_text(encoding="utf-8")
    tomllib = pytest.importorskip("tomllib", reason="tomllib is Python 3.11+")
    cfg = tomllib.loads((Path(__file__).resolve().parents[3] / "pyproject.toml").read_text(encoding="utf-8"))
    assert "vendor/axe-core/*" in cfg["tool"]["setuptools"]["package-data"]["*"]
