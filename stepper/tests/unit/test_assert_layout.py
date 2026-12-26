"""
assert_layout and web_screenshot: the browser-free half.

The probes themselves run in a page, so the DOM rules are exercised against real
HTML in stepper/tests/test_layout_in_browser.py (it needs a chromium). What the
unit suite holds is everything around them: the Python rule list equals the
script's, the params are validated, a violation list becomes a failed step that
names each one, and a probe that cannot run is a failure rather than a pass.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from stepper.engine.actions import measurement
from stepper.engine.actions.basic import WebScreenshotAction
from stepper.engine.actions.factory import build_default_registry
from stepper.engine.actions.measurement import (EXTRA_LAYOUT_RULES, LAYOUT_RULES, AssertLayoutAction, _checks_rule,
                                                format_violations)
from stepper.engine.interfaces import ExecutionContext, StepConfig


def _step(action, **extra):
    return StepConfig(action=action, description="d", extra=extra)


def _page(report=None, error=None):
    page = MagicMock()
    page.evaluate = AsyncMock(side_effect=error) if error else AsyncMock(return_value=report)
    page.screenshot = AsyncMock()
    return page


def _violation(**kw):
    return {"rule": "clipped-text", "selector": '[data-testid="row-3"]', "text": "alice@x.example",
            "rect": {"x": 10, "y": 20, "width": 120, "height": 24}, "detail": "text is cut off", **kw}


async def _run(action, page, step):
    return await action.execute(page, step, None, ExecutionContext())


# ── The script and the rule list agree ───────────────────────────────────────

def _script_rules(name="RULES"):
    src = (Path(measurement.__file__).parent / "layout_probes.js").read_text(encoding="utf-8")
    block = re.search(rf"var {name} = \[(.*?)\];", src, re.S).group(1)
    return tuple(re.findall(r'"([a-z-]+)"', block))


def test_the_python_rule_list_is_the_scripts():
    assert _script_rules() == LAYOUT_RULES
    assert _script_rules("EXTRA_RULES") == EXTRA_LAYOUT_RULES


def test_a_flow_can_name_the_extra_rules():
    assert _checks_rule(["row-heights", "overlap"]) is None
    assert "row-heights" in _checks_rule(["row-height"])


async def test_controls_nobody_could_judge_are_counted():
    page = _page({"viewport": None, "rules": ["covered-control"], "violations": [], "offScreen": 3})
    result = await _run(AssertLayoutAction(), page, _step("assert_layout", checks=["covered-control"]))
    assert result.output["off_screen"] == 3


def test_the_script_is_one_expression_that_exposes_run():
    src = (Path(measurement.__file__).parent / "layout_probes.js").read_text(encoding="utf-8").strip()
    assert src.startswith("/*") and src.endswith("})()")
    assert "run: run" in src


# ── assert_layout ─────────────────────────────────────────────────────────────

async def test_no_violation_passes_and_reports_the_rules_it_ran():
    page = _page({"viewport": {"width": 1280, "height": 800, "phone": False}, "rules": list(LAYOUT_RULES), "violations": []})
    result = await _run(AssertLayoutAction(), page, _step("assert_layout"))
    assert result.status == "passed"
    assert result.output["rules"] == list(LAYOUT_RULES)


async def test_every_violation_is_listed_not_just_the_first():
    report = {"viewport": {"width": 390, "height": 844, "phone": True}, "rules": ["clipped-text"],
              "violations": [_violation(), _violation(selector="#b", rule="page-hscroll", text="", detail="the page is 900px wide")]}
    result = await _run(AssertLayoutAction(), _page(report), _step("assert_layout"))
    assert result.status == "failed"
    assert "2 violation(s) at 390x844" in result.error
    assert '[clipped-text] [data-testid="row-3"] "alice@x.example"' in result.error
    assert "[page-hscroll] #b" in result.error
    assert result.output["violations"] == report["violations"]


async def test_options_reach_the_probes_in_the_pages_own_spelling():
    page = _page({"viewport": {}, "rules": [], "violations": []})
    await _run(AssertLayoutAction(), page, _step(
        "assert_layout", checks=["page-hscroll"], ignore=".ads", min_target=40, phone_max=600))
    expr = page.evaluate.call_args.args[0]
    opts = json.loads(re.search(r"probes\.run\((\{.*\})\); \}$", expr, re.S).group(1))
    assert opts == {"checks": ["page-hscroll"], "ignore": [".ads"], "minTarget": 40, "phoneMax": 600}


async def test_the_defaults_are_every_rule_at_24px_and_768():
    page = _page({"viewport": {}, "rules": [], "violations": []})
    await _run(AssertLayoutAction(), page, _step("assert_layout"))
    expr = page.evaluate.call_args.args[0]
    opts = json.loads(re.search(r"probes\.run\((\{.*\})\); \}$", expr, re.S).group(1))
    assert opts == {"ignore": [], "minTarget": 24, "phoneMax": 768}      # no `checks`: all rules


@pytest.mark.parametrize("checks", [[], ["no-such-rule"], "page-hscroll"])
async def test_a_bad_checks_value_fails_the_step_rather_than_running_nothing(checks):
    page = _page({"viewport": {}, "rules": [], "violations": []})
    result = await _run(AssertLayoutAction(), page, _step("assert_layout", checks=checks))
    assert result.status == "failed"
    assert "checks" in result.error
    page.evaluate.assert_not_called()


async def test_a_probe_that_cannot_run_is_a_failure_not_a_pass():
    page = _page(error=RuntimeError("Execution context was destroyed\nstack..."))
    result = await _run(AssertLayoutAction(), page, _step("assert_layout"))
    assert result.status == "failed"
    assert "could not run" in result.error and "Execution context was destroyed" in result.error


def test_format_violations_names_rule_element_text_rect_and_reason():
    out = format_violations([_violation()], {"width": 390, "height": 844})
    assert out.splitlines()[0] == "assert_layout: 1 violation(s) at 390x844"
    assert out.splitlines()[1].strip().startswith('[clipped-text] [data-testid="row-3"] "alice@x.example" @ 10,20 120x24')
    assert out.endswith("text is cut off")


def test_it_is_registered_read_only_and_never_takes_an_element():
    action = build_default_registry().create("assert_layout")
    assert action.read_only and action.domain == "web"
    assert "element" not in action.fields


def test_the_book_params_validate_a_flow():
    from stepper.agent_api import validate_flow
    good = {"name": "n", "steps": [{"action": "assert_layout", "domain": "web", "description": "d",
                                    "extra": {"checks": ["page-hscroll"], "min_target": 40}}]}
    assert validate_flow(good)["ok"], validate_flow(good)
    for extra in ({"checks": ["nope"]}, {"checks": []}, {"min_target": 0}, {"mintarget": 40}):
        bad = {"name": "n", "steps": [{"action": "assert_layout", "domain": "web", "description": "d", "extra": extra}]}
        assert not validate_flow(bad)["ok"], extra


# ── web_screenshot ────────────────────────────────────────────────────────────

async def test_web_screenshot_saves_a_named_png_in_the_run_folder(tmp_path):
    page = _page()
    result = await _run(WebScreenshotAction(tmp_path / "shots"), page, _step("web_screenshot", name="orders-phone"))
    assert result.status == "passed"
    expected = tmp_path / "shots" / "orders-phone.png"
    assert result.screenshot == str(expected)
    page.screenshot.assert_awaited_once()
    kw = page.screenshot.call_args.kwargs
    assert kw["path"] == str(expected) and kw["full_page"] is True
    assert expected.parent.is_dir()


async def test_a_png_suffix_is_not_doubled_and_full_page_can_be_turned_off(tmp_path):
    page = _page()
    result = await _run(WebScreenshotAction(tmp_path), page, _step("web_screenshot", name="a.png", full_page=False))
    assert result.screenshot == str(tmp_path / "a.png")
    assert page.screenshot.call_args.kwargs["full_page"] is False


@pytest.mark.parametrize("name", ["", "   ", "../escape", "a/b", "/etc/passwd", ".hidden", "x" * 200, None, 5])
async def test_a_missing_or_unsafe_name_fails_and_writes_nothing(tmp_path, name):
    page = _page()
    extra = {} if name is None else {"name": name}
    result = await _run(WebScreenshotAction(tmp_path), page, _step("web_screenshot", **extra))
    assert result.status == "failed"
    assert "name" in result.error
    page.screenshot.assert_not_called()


def test_the_book_rejects_an_unsafe_name_at_validate_time():
    from stepper.agent_api import validate_flow
    flow = {"name": "n", "steps": [{"action": "web_screenshot", "domain": "web", "description": "d",
                                    "extra": {"name": "../x"}}]}
    assert not validate_flow(flow)["ok"]
    flow["steps"][0]["extra"]["name"] = "x"
    assert validate_flow(flow)["ok"]


def test_web_screenshot_is_registered_with_the_runs_screenshots_dir(tmp_path):
    action = build_default_registry(screenshots_dir=tmp_path).create("web_screenshot")
    assert action._screenshots_dir == tmp_path


def test_the_probe_script_ships_in_the_package_data():
    tomllib = pytest.importorskip("tomllib", reason="tomllib is Python 3.11+")
    cfg = tomllib.loads((Path(__file__).resolve().parents[3] / "pyproject.toml").read_text())
    assert "layout_probes.js" in cfg["tool"]["setuptools"]["package-data"]["*"]
