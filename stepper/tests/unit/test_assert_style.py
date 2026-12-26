"""
assert_style: the browser-free half.

What the page uses is read by style_probes.js, exercised on real HTML in
stepper/tests/test_style_in_browser.py. Here: a rules file is checked before it is
trusted, each rule catches what it names, and a check that did not happen is never
a pass.
"""
from __future__ import annotations

import json
import tomllib
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from stepper.engine.actions import style
from stepper.engine.actions.factory import build_default_registry
from stepper.engine.actions.style import (AssertStyleAction, check_rules, draft_rules,
                                          find_violations, rules_for, screen_size)
from stepper.engine.interfaces import ExecutionContext, StepConfig

EX = [{"selector": "#a", "text": "Hi"}]


def _seen(text=(("Inter", 16, 3),), spacing=(), edges=(("left", 20, 1),), width=390, controls=()):
    return {
        "viewport": {"width": width, "height": 844},
        "text": [{"font": f, "size": s, "count": n, "examples": EX} for f, s, n in text],
        "spacing": None if spacing is None else
                   [{"property": p, "value": v, "count": n, "examples": EX} for p, v, n in spacing],
        "edges": [{"side": s, "distance": d, "count": n, "examples": EX} for s, d, n in edges],
        "controls": [{"height": h, "count": n, "examples": EX} for h, n in controls],
    }


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(style, "_data_root", lambda: tmp_path)
    return tmp_path


async def _run(seen, **extra):
    page = MagicMock()
    page.evaluate = AsyncMock(side_effect=seen) if isinstance(seen, Exception) else AsyncMock(return_value=seen)
    step = StepConfig(action="assert_style", description="d", extra=extra)
    return await AssertStyleAction().execute(page, step, None, ExecutionContext())


def _write(folder: Path, rules, name="style_rules.json"):
    (folder / name).write_text(rules if isinstance(rules, str) else json.dumps(rules))


@pytest.mark.parametrize("width, name", [(390, "phone"), (767, "phone"), (768, "tablet"),
                                         (1023, "tablet"), (1024, "desktop"), (1440, "desktop")])
def test_a_width_has_a_name(width, name):
    assert screen_size(width) == name


def test_the_viewport_presets_land_on_their_own_name():
    from stepper.domains.web.viewport import PRESETS
    assert {screen_size(v.width): n for n, v in PRESETS.items()} == {n: n for n in style.SIZES}


@pytest.mark.parametrize("rules, why", [
    ({}, "at least one of"),
    ([], "at least one of"),
    ({"font": ["Inter"]}, "did you mean 'fonts'?"),
    ({"fonts": []}, "list of font names"),
    ({"fonts": "Inter"}, "list of font names"),
    ({"text_sizes": [16, 0]}, "greater than 0"),
    ({"spacing_step": True}, "greater than 0"),
    ({"spacing_step": 0}, "greater than 0"),
    ({"min_text_size": {}}, "names no screen size"),
    ({"min_text_size": {"mobile": 14}}, "unknown screen size 'mobile'"),
    ({"min_text_size": {"phone": "14"}}, "min_text_size.phone must be"),
])
def test_a_bad_rules_file_is_refused(rules, why):
    assert why in check_rules(rules)


def test_a_value_may_be_given_per_size():
    rules = {"spacing_step": 4, "min_text_size": {"phone": 14}, "fonts": {"desktop": ["Inter"]}}
    assert check_rules(rules) is None
    assert rules_for(rules, "phone") == {"spacing_step": 4, "min_text_size": 14}


@pytest.mark.parametrize("rules, seen, expected", [
    ({"fonts": ["inter"]}, _seen(text=[("Inter", 16, 1), ("Arial", 16, 2), ("Arial", 12, 1)]),
     [("fonts", "Arial", 3)]),
    ({"text_sizes": [16]}, _seen(text=[("Inter", 16.1, 1), ("Inter", 15, 2)]), [("text_sizes", 15, 2)]),
    ({"min_text_size": 14}, _seen(text=[("Inter", 14, 1), ("Inter", 13, 2)]), [("min_text_size", 13, 2)]),
    # One size is one finding, even when it breaks both rules.
    ({"min_text_size": 14, "text_sizes": [16]}, _seen(text=[("Inter", 13, 1)]), [("min_text_size", 13, 1)]),
    ({"spacing_step": 4}, _seen(spacing=[("margin", 8, 1), ("padding", 10, 2), ("gap", 12.1, 1)]),
     [("spacing_step", 10, 2)]),
    ({"control_heights": [36, 44]}, _seen(controls=[(36.4, 5), (44, 1), (37, 2)]), [("control_heights", 37, 2)]),
    ({"min_side_margin": 16}, _seen(edges=[("left", 4, 1), ("left", 8, 2), ("left", 16, 9), ("right", 15.9, 1)]),
     [("min_side_margin", 4, 3)]),
])
def test_each_rule_catches_what_it_names(rules, seen, expected):
    assert [(v["rule"], v["value"], v["count"]) for v in find_violations(rules, seen)] == expected


async def test_a_page_that_follows_the_rules_passes(project):
    _write(project, {"fonts": ["Inter"], "text_sizes": [16]})
    result = await _run(_seen())
    assert result.status == "passed", result.error
    assert result.output["screen_size"] == "phone"


async def test_a_violation_fails_and_says_where(project):
    _write(project, {"text_sizes": [14]})
    result = await _run(_seen())
    assert result.status == "failed"
    assert ('at 390x844 (phone)\n  [text_sizes] 16px text is not in the list; the nearest is 14px: '
            '#a "Hi" and 2 more') in result.error


@pytest.mark.parametrize("rules, seen, why", [
    (None, _seen(), '"suggest": true'),
    ("{oops", _seen(), "could not be read as JSON"),
    ({"fnts": ["Inter"]}, _seen(), "unknown rule"),
    ({"fonts": ["Inter"]}, _seen(text=()), "shows no text"),
    ({"min_text_size": {"desktop": 12}}, _seen(), "no rule for a phone screen"),
    ({"spacing_step": 4}, _seen(spacing=None), "cannot report spacing"),
    ({"fonts": ["Inter"]}, RuntimeError("page crashed"), "could not be measured: page crashed"),
])
async def test_a_check_that_did_not_happen_is_a_failure(project, rules, seen, why):
    if rules is not None:
        _write(project, rules)
    result = await _run(seen)
    assert result.status == "failed" and why in result.error


async def test_the_rules_file_must_be_json(project):
    assert ".json" in (await _run(_seen(), rules=".env")).error


async def test_suggest_drafts_one_file_over_several_sizes_and_leaves_the_rules_alone(project):
    _write(project, {"fonts": ["Mine"]})
    phone = _seen(text=[("Inter", 16, 5), ("Inter", 13.5, 1)], spacing=[("margin", 8, 8), ("gap", 12, 2)],
                  edges=[("left", 16.4, 1)])
    desktop = _seen(text=[("Lora", 20, 1)], spacing=[("margin", 12, 1)], edges=[("left", 40, 1)], width=1440)
    assert (await _run(phone, suggest=True)).status == "passed"
    result = await _run(desktop, suggest=True)
    drafted = json.loads((project / "style_rules.suggested.json").read_text())
    assert drafted == result.output["suggested"] == {
        "fonts": ["Inter", "Lora"], "text_sizes": [13.5, 16, 20],
        "min_text_size": {"phone": 13, "desktop": 20}, "spacing_step": 4,
        "min_side_margin": {"phone": 16, "desktop": 40}}
    assert json.loads((project / "style_rules.json").read_text()) == {"fonts": ["Mine"]}


@pytest.mark.parametrize("spacing", [[("margin", 8, 3)], [("margin", 7, 9), ("gap", 8, 1)], []])
def test_a_draft_is_a_valid_rules_file_the_page_passes(spacing):
    seen = _seen(spacing=spacing, edges=[("left", 0, 1)])
    draft = draft_rules(seen, "phone")
    assert check_rules(draft) is None
    assert "min_side_margin" not in draft          # text already touches the edge: no margin to keep
    assert find_violations(rules_for(draft, "phone"), seen) == []


def test_a_later_page_lowers_the_draft_for_the_same_size():
    first = draft_rules(_seen(edges=[("left", 24, 1)]), "phone")
    assert draft_rules(_seen(edges=[("left", 16, 1)]), "phone", first)["min_side_margin"] == {"phone": 16}


def test_pages_that_share_no_spacing_step_draft_none_in_any_order():
    on, off = _seen(spacing=[("margin", 8, 5)]), _seen(spacing=[("margin", 17.6, 5)])
    for first, second in ((on, off), (off, on)):
        assert "spacing_step" not in draft_rules(second, "phone", draft_rules(first, "phone"))


async def test_the_output_counts_what_the_page_uses(project):
    _write(project, {"fonts": ["Inter"]})
    result = await _run(_seen(text=[("Inter", 13, 1), ("Inter", 16, 4)], spacing=[("gap", 8, 2)],
                              controls=[(36, 3)]))
    assert result.output["used"] == {"fonts": {"Inter": 5}, "text_sizes": {"16px": 4, "13px": 1},
                                     "spacing": {"gap 8px": 2}, "control_heights": {"36px": 3}}


def test_it_is_registered_and_shipped():
    assert build_default_registry().create("assert_style").action_name == "assert_style"
    cfg = tomllib.loads((Path(style.__file__).parents[3] / "pyproject.toml").read_text())
    assert "style_probes.js" in cfg["tool"]["setuptools"]["package-data"]["*"]
