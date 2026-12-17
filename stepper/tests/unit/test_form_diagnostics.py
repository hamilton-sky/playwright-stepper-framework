"""Form diagnostic regressions use only fake browser inputs."""
from __future__ import annotations

import io
import json
import logging
from secrets import token_hex
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from poms.shared.driver import PlaywrightDriver
from stepper.engine.actions.factory import build_default_registry
from stepper.engine.interfaces import StepConfig
from stepper.engine.reporter.redact import MASK, RedactingFormatter, form_scope, redact_output
from stepper.engine.reporter.reporters import ConsoleReporter
from stepper.engine.reporter.run_report_reporter import RunReportReporter
from stepper.engine.runner.step_runner import StepRunner


@pytest.mark.parametrize("nested", [False, True])
async def test_store_masks_value_before_later_fill(tmp_path, caplog, nested):
    private = token_hex(3)
    ordinary = token_hex(3)
    source = SimpleNamespace(inner_text=AsyncMock(return_value=private))
    public_source = SimpleNamespace(inner_text=AsyncMock(return_value=ordinary))
    destination = SimpleNamespace(
        scroll_into_view_if_needed=AsyncMock(), fill=AsyncMock(),
    )

    async def resolve(page, element, description, **kwargs):
        locator = {
            "#private": SimpleNamespace(first=source),
            "#public": SimpleNamespace(first=public_source),
            "#destination": destination,
        }[element["css"]]
        return SimpleNamespace(found=True, confidence=.95, method="css", locator=locator)

    reports = RunReportReporter(reports_base=str(tmp_path), test_name="form-diagnostics")
    resolver = MagicMock(resolve=resolve)
    runner = StepRunner(
        page=object(), action_factory=build_default_registry(),
        reporter=reports, resolver=resolver,
    )
    fill = {"action": "fill", "element": {"css": "#destination"}, "input_value": "{{ entry }}"}
    steps = [
        StepConfig(action="store", element={"css": "#private"}, extra={"key": "entry"}),
        StepConfig(action="store", element={"css": "#public"}, extra={"key": "ordinary"}),
        StepConfig(**fill),
    ]
    if nested:
        # This wrapper is skipped; provenance still has to walk its child definitions.
        steps[-1] = StepConfig(
            action="for_each_item", when={"context_key_exists": "missing"}, extra={"steps": [fill]},
        )

    caplog.set_level(logging.INFO)
    log_buffer = io.StringIO()
    handler = logging.StreamHandler(log_buffer)
    handler.setFormatter(RedactingFormatter())
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        with form_scope(set()):
            reports.start_suite("form-diagnostics")
            results, context = await runner.run(steps)
            reports.finish_suite()
    finally:
        root.removeHandler(handler)
        handler.close()
    rendered_log = log_buffer.getvalue()
    progress = (reports.manager.current_test_dir / "progress.jsonl").read_text()
    store_rows = [json.loads(row) for row in progress.splitlines()[:2]]

    assert results[0].status == results[1].status == "passed"
    if nested:
        assert results[2].status == "skipped"
    context_retained = context.get("entry") == private
    assert context_retained, "stored execution value changed"
    result_retained = results[0].output["entry"] == private
    assert result_retained, "producer result changed"
    progress_masked = store_rows[0]["output"]["entry"] == MASK
    assert progress_masked, "progress exposed the producer value"
    ordinary_retained = store_rows[1]["output"]["ordinary"] == ordinary
    assert ordinary_retained, "ordinary store result was masked"
    log_masked = private not in rendered_log
    assert log_masked, "store log exposed the producer value"
    log_retained = ordinary in rendered_log
    assert log_retained, "ordinary store log was masked"
    if not nested:
        assert results[2].status == "passed"
        submitted_original = destination.fill.await_args.args[0] == private
        assert submitted_original, "fill received a changed value"


def test_diagnostics_keep_known_reason_and_locator_when_value_matches():
    with form_scope({"readonly", "abcdefgh"}):
        rendered = redact_output({
            "error": "readonly at #abcdefgh; value=readonly",
            "element": {"css": "#abcdefgh"},
        })

    assert rendered["error"] == f"readonly at #abcdefgh; value={MASK}"
    assert rendered["element"]["css"] == "#abcdefgh"


@pytest.mark.parametrize("use_driver", [True, False])
async def test_opaque_fill_failure_masks_short_value(use_driver, capsys):
    private = token_hex(3)
    selector = "#destination"

    received = []

    async def reject(*args, **kwargs):
        received.append(args[-1])
        raise RuntimeError(f"Opaque browser failure ({private})")

    locator = SimpleNamespace(
        scroll_into_view_if_needed=AsyncMock(), fill=reject,
    )
    step = StepConfig(action="fill", element={"css": selector}, input_value=private)
    if use_driver:
        driver = PlaywrightDriver(SimpleNamespace(fill=reject))
        with pytest.raises(Exception) as err:
            await driver.fill(selector, private)
        rendered = str(err.value)
    else:
        resolver = MagicMock(resolve=AsyncMock(return_value=SimpleNamespace(
            found=True, confidence=.95, method="css", locator=locator,
        )))
        reporter = ConsoleReporter()
        runner = StepRunner(
            page=object(), action_factory=build_default_registry(),
            reporter=reporter, resolver=resolver,
        )
        with form_scope(set()):
            results, _ = await runner.run([step])
        assert results[0].status == "failed"
        rendered = capsys.readouterr().out + results[0].error

    submitted_original = received == [private]
    assert submitted_original, "fill received a changed value"
    error_masked = private not in rendered
    assert error_masked, "driver exception exposed the fill value"
    assert "fill" in rendered.lower()
    assert selector in rendered
    assert MASK in rendered


@pytest.mark.parametrize("case", ["expected", "actual", "passed", "ordinary"])
async def test_assert_text_masks_known_form_data_in_diagnostics(case, caplog):
    from stepper.engine.reporter.run_report_reporter import step_row

    private = token_hex(3)
    actual = f"Echo: {private}" if case in ("actual", "passed") else "Visible text"
    expected = private if case in ("expected", "passed") else "Expected text"
    fake = SimpleNamespace(
        scroll_into_view_if_needed=AsyncMock(), fill=AsyncMock(),
        first=SimpleNamespace(inner_text=AsyncMock(return_value=actual)),
    )
    resolver = MagicMock(resolve=AsyncMock(return_value=SimpleNamespace(
        found=True, confidence=.95, method="css", locator=fake,
    )))
    registry = build_default_registry()
    fill = StepConfig(action="fill", element={"css": "#entry"}, input_value=private)
    check = StepConfig(action="assert_text", element={"css": "#echo"}, extra={
        "expected": expected, "contains": case == "passed",
    })

    with form_scope(set()), caplog.at_level(logging.INFO):
        assert (await registry.create("fill").execute(object(), fill, resolver)).status == "passed"
        result = await registry.create("assert_text").execute(object(), check, resolver)
        row = redact_output(step_row(1, result))

    assert result.status == ("passed" if case == "passed" else "failed")
    assert check.extra["expected"] == expected
    diagnostics = caplog.text + json.dumps(row, ensure_ascii=False)
    private_hidden = private not in diagnostics
    assert private_hidden, "assert_text exposed known form data"
    assert "assert_text" in diagnostics
    assert (MASK in diagnostics) if case != "ordinary" else ("Visible text" in diagnostics)


async def test_value_selector_masks_data_but_keeps_matching_identifier():
    private = token_hex(4)
    identifier = f"#{private}"
    selector = f"input[value='{private}']{identifier}"

    async def fail_fill(*args, **kwargs):
        raise RuntimeError("Opaque browser failure")

    fake = SimpleNamespace(scroll_into_view_if_needed=AsyncMock(), fill=fail_fill)
    resolver = MagicMock(resolve=AsyncMock(return_value=SimpleNamespace(
        found=True, confidence=.95, method="css", locator=fake,
    )))
    step = StepConfig(action="fill", element={"css": selector}, input_value=private)
    with form_scope({private}):
        snapshot = redact_output({"element": step.element})
        with pytest.raises(RuntimeError) as exc:
            await build_default_registry().create("fill").execute(object(), step, resolver)

    expected = f"input[value='{MASK}']{identifier}"
    snapshot_safe = snapshot["element"]["css"] == expected
    error_safe = expected in str(exc.value) and selector not in str(exc.value)
    original_used = resolver.resolve.await_args.args[1]["css"] == selector
    assert snapshot_safe, "selector output retained form data or obscured an identifier"
    assert error_safe, "fill diagnostic retained form data or obscured an identifier"
    assert original_used, "selector changed before browser resolution"


@pytest.mark.parametrize("selector", ["input[data-name={}]", "//input[@data-label='{}']"])
def test_selector_data_attributes_hide_form_values(selector):
    private = token_hex(8)
    key = "xpath" if selector.startswith("//") else "css"
    with form_scope({private}):
        snapshot = redact_output({"element": {key: selector.format(private)}})
    assert snapshot["element"][key] == selector.format(MASK)
