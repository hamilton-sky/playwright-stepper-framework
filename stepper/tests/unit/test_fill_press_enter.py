"""
fill types; it does not submit unless asked.

`fill` pressed Enter after every value by default. In a multi-field form that
submits on the first field: in both SauceDemo heal workflows, filling the
password submitted the login before the "Click the Login button" step ran, so
that click never reached the page — let alone the healer. Enter is now opt-in
with `extra.press_enter: true`.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from stepper.engine.actions.factory import build_default_registry
from stepper.engine.interfaces import StepConfig


def _found_resolver():
    locator = MagicMock()
    locator.scroll_into_view_if_needed = AsyncMock()
    locator.fill = AsyncMock()
    locator.press = AsyncMock()
    resolver = MagicMock()
    resolver.resolve = AsyncMock(return_value=MagicMock(
        found=True, confidence=0.95, method="css", locator=locator))
    return resolver, locator


async def _fill(extra=None):
    resolver, locator = _found_resolver()
    step = StepConfig(action="fill", description="type the username",
                      element={"css": "#user-name"}, input_value="standard_user",
                      extra=extra or {})
    result = await build_default_registry().create("fill").execute(
        MagicMock(), step, resolver, None, None
    )
    return result, locator


async def test_fill_does_not_press_enter_by_default():
    result, locator = await _fill()

    assert result.status == "passed"
    locator.fill.assert_awaited_once_with("standard_user", timeout=5_000)
    locator.press.assert_not_awaited()


async def test_press_enter_true_submits():
    result, locator = await _fill({"press_enter": True})

    assert result.status == "passed"
    locator.press.assert_awaited_once_with("Enter")


@pytest.mark.parametrize("value", [False, None])
async def test_press_enter_false_or_absent_does_not_submit(value):
    extra = {} if value is None else {"press_enter": value}
    _, locator = await _fill(extra)

    locator.press.assert_not_awaited()


async def test_legacy_pom_fill_without_registration_callback():
    from poms.shared.base_page import BasePage

    value = "standalone example"
    page = BasePage.__new__(BasePage)
    page._resolver = None
    page._driver = AsyncMock()

    filled = await page._resolve_and_fill({"css": "#entry"}, value)

    assert filled
    selector, submitted_value = page._driver.fill.call_args.args
    assert selector == "#entry"
    original_value_preserved = submitted_value == value
    assert original_value_preserved


async def test_successful_fill_masks_progress_results_and_allure(tmp_path, capsys):
    import json
    from secrets import token_hex

    from stepper.engine.reporter.redact import MASK, form_scope
    from stepper.engine.reporter.reporters import AllureReporter, CompositeReporter, ConsoleReporter
    from stepper.engine.reporter.run_report_reporter import RunReportReporter

    value = token_hex(18)
    resolver, locator = _found_resolver()
    step = StepConfig(action="fill", description=f"Fill #entry with {value}",
                      element={"css": "#entry"}, input_value=value)
    reports = RunReportReporter(reports_base=str(tmp_path / "reports"), test_name="privacy")
    allure = AllureReporter(str(tmp_path / "allure"))
    composite = CompositeReporter([ConsoleReporter(), reports, allure])
    with form_scope(set()):
        composite.start_suite("privacy")
        result = await build_default_registry().create("fill").execute(
            MagicMock(), step, resolver, None, None,
        )
        composite.record_step(result)
        composite.finish_suite()

    assert result.status == "passed"
    assert result.confidence == 0.95
    received = locator.fill.await_args.args[0] == value
    assert received, "fill received a changed value"
    run_dir = reports.manager.current_test_dir
    outputs = {
        "console": capsys.readouterr().out,
        "progress": (run_dir / "progress.jsonl").read_text(),
        "results": (run_dir / "results.json").read_text(),
        "Allure": next((tmp_path / "allure").glob("*-result.json")).read_text(),
    }
    for label, output in outputs.items():
        exposed = value in output
        assert not exposed, label
        assert "#entry" in output, label
        decoded = json.dumps(json.loads(output), ensure_ascii=False) if label != "console" else output
        assert MASK in decoded, label

    progress = json.loads(outputs["progress"])
    assert progress["action"] == "fill"
    assert progress["status"] == "passed"
    assert progress["confidence"] == 0.95
    assert json.loads(outputs["Allure"])["steps"][0]["status"] == "passed"
