"""
RunReportReporter — the observer that turns a run into the reports/ tree.

It sits between StepRunner and RunReportManager: the manager knows how to write
files, this decides what goes in them. Four artifacts per run, and the numbers
in them are what anyone later reads to decide whether a run was healthy.

The arithmetic is where the risk is, and specifically in what each denominator
excludes. A skipped step is not a failure and must not drag the success rate
down; it is also not a step that took time, so it must not drag the average step
duration down either. Both are easy to get wrong in a way that still produces a
plausible-looking number.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from secrets import token_hex
from unittest.mock import AsyncMock, patch

import pytest

from stepper.engine.interfaces import StepConfig, StepResult

from stepper.engine.reporter.run_report_reporter import (
    RunReportReporter as ReportReporter,
)


@pytest.fixture
def reporter(tmp_path) -> ReportReporter:
    return ReportReporter(
        reports_base=str(tmp_path / "reports"),
        test_name="sd_smoke",
        run_num=1,
        browser="firefox",
        headless=False,
    )


@pytest.fixture
def suite_start():
    start = datetime(2026, 1, 1)
    with patch("stepper.engine.reporter.run_report_reporter.datetime") as clock:
        clock.now.side_effect = [start, start + timedelta(microseconds=10_750)]
        yield start


def _result(status="passed", description="do the thing", **kw) -> StepResult:
    return StepResult(
        step=StepConfig(action="click", description=description),
        status=status,
        **kw,
    )


def _artifact(reporter: ReportReporter, name: str) -> dict:
    assert reporter.manager.current_test_dir is not None
    return json.loads((reporter.manager.current_test_dir / name).read_text())


def _run(reporter: ReportReporter, *results: StepResult, suite="sd_smoke_test.json") -> None:
    reporter.start_suite(suite)
    for r in results:
        reporter.record_step(r)
    reporter.finish_suite()


# ── Lifecycle ─────────────────────────────────────────────────────────────────

def test_finishing_without_starting_says_so_rather_than_writing_nothing(reporter):
    """
    A run that dies during setup reaches finish_suite with no suite started.
    Writing a zero-step report would put a phantom run in the cross-test summary.
    """
    assert reporter.finish_suite() == "No suite started"
    assert reporter.manager.current_test_dir is None


def test_starting_a_suite_creates_the_run_directory(reporter):
    reporter.start_suite("sd_smoke_test.json")

    assert reporter.manager.current_test_dir is not None
    assert reporter.manager.current_test_dir.is_dir()


def test_all_four_artifacts_are_written(reporter):
    _run(reporter, _result())

    for name in ("metadata.json", "summary.json", "results.json", "step_timings.json"):
        assert (reporter.manager.current_test_dir / name).exists(), f"{name} missing"


def test_a_second_suite_does_not_inherit_the_first_one_s_steps(reporter):
    """The data-driven runner reuses one reporter across rows."""
    _run(reporter, _result("failed"), _result("failed"))
    _run(reporter, _result("passed"))

    assert _artifact(reporter, "summary.json")["total_steps"] == 1


# ── Metadata ──────────────────────────────────────────────────────────────────

def test_metadata_records_how_the_run_was_configured(reporter):
    _run(reporter, _result(), _result())

    metadata = _artifact(reporter, "metadata.json")
    assert metadata["test_name"] == "sd_smoke"
    assert metadata["browser"] == "firefox"
    assert metadata["headless"] is False
    assert metadata["step_count"] == 2


def test_the_suite_name_is_recorded_without_its_path_or_extension(reporter):
    """It is a workflow file path; the stem is what a human recognises."""
    _run(reporter, _result(), suite="stepper/sites/saucedemo/workflows/sd_happy_path.json")

    assert _artifact(reporter, "metadata.json")["suite_name"] == "sd_happy_path"


# ── Summary arithmetic ────────────────────────────────────────────────────────

def test_the_summary_counts_each_status(reporter):
    _run(reporter, _result("passed"), _result("failed"), _result("skipped"), _result("passed"))

    summary = _artifact(reporter, "summary.json")
    assert (summary["passed"], summary["failed"], summary["skipped"]) == (2, 1, 1)
    assert summary["total_steps"] == 4


def test_a_skipped_step_does_not_count_against_the_success_rate(reporter):
    """
    A step whose `when` was false did not fail. Putting it in the denominator
    would make a workflow look worse the more conditional logic it has.
    """
    _run(reporter, _result("passed"), _result("skipped"), _result("skipped"))

    assert _artifact(reporter, "summary.json")["success_rate"] == 1.0


def test_the_success_rate_is_the_share_of_attempted_steps_that_passed(reporter):
    _run(reporter, _result("passed"), _result("passed"), _result("failed"), _result("skipped"))

    assert _artifact(reporter, "summary.json")["success_rate"] == pytest.approx(2 / 3)


def test_a_run_of_only_skipped_steps_does_not_divide_by_zero(reporter):
    _run(reporter, _result("skipped"), _result("skipped"))

    assert _artifact(reporter, "summary.json")["success_rate"] == 1.0


def test_an_empty_suite_is_written_rather_than_skipped(reporter, suite_start):
    """A workflow that matched no steps still needs an artifact saying so."""
    _run(reporter)

    summary = _artifact(reporter, "summary.json")
    assert summary["total_steps"] == 0
    assert summary["success_rate"] == 1.0
    timings = _artifact(reporter, "step_timings.json")
    assert timings["total_duration_ms"] == 10
    assert timings["avg_step_duration_ms"] == 0
    assert timings["steps"] == []


# ── Step results ──────────────────────────────────────────────────────────────

def test_steps_are_numbered_from_one_in_order(reporter):
    _run(reporter, _result(description="first"), _result(description="second"))

    steps = _artifact(reporter, "results.json")["steps"]
    assert [s["num"] for s in steps] == [1, 2]
    assert [s["description"] for s in steps] == ["first", "second"]


def test_a_step_with_no_description_falls_back_to_its_action(reporter):
    _run(reporter, _result(description=""))

    assert _artifact(reporter, "results.json")["steps"][0]["description"] == "click"


def test_a_skipped_step_carries_its_reason_and_no_error(reporter):
    _run(reporter, _result("skipped", skip_reason="when=false", error="leftover"))

    step = _artifact(reporter, "results.json")["steps"][0]
    assert step["skip_reason"] == "when=false"
    assert step["error"] == ""


def test_a_failed_step_carries_its_error_and_no_skip_reason(reporter):
    _run(reporter, _result("failed", error="boom", skip_reason="leftover"))

    step = _artifact(reporter, "results.json")["steps"][0]
    assert step["error"] == "boom"
    assert step["skip_reason"] == ""


def test_screenshots_are_recorded_by_filename_not_absolute_path(reporter):
    """
    They live beside the report. An absolute path from the machine that ran it
    is meaningless to anyone reading the artifact later.
    """
    _run(reporter, _result(screenshots=["/tmp/run/step_01.png", "/tmp/run/step_02.png"]))  # nosec B108 - a path string the test never creates

    assert _artifact(reporter, "results.json")["steps"][0]["screenshots"] == [
        "step_01.png", "step_02.png",
    ]


def test_a_single_screenshot_is_recorded_as_a_one_item_list(reporter):
    _run(reporter, _result(screenshot="/tmp/run/only.png"))  # nosec B108 - a path string the test never creates

    assert _artifact(reporter, "results.json")["steps"][0]["screenshots"] == ["only.png"]


def test_a_step_with_no_screenshot_records_an_empty_list(reporter):
    _run(reporter, _result())

    assert _artifact(reporter, "results.json")["steps"][0]["screenshots"] == []


def test_heal_attempts_appear_only_when_healing_happened(reporter):
    """
    The key is conditional so an ordinary run's results.json is not littered
    with "heal_attempts": 0 on every step.
    """
    _run(reporter, _result("healed", heal_attempts=2), _result("passed"))

    steps = _artifact(reporter, "results.json")["steps"]
    assert steps[0]["heal_attempts"] == 2
    assert "heal_attempts" not in steps[1]


def test_step_output_is_preserved(reporter):
    _run(reporter, _result(output={"books": ["Dune"]}))

    assert _artifact(reporter, "results.json")["steps"][0]["output"] == {"books": ["Dune"]}


def test_confidence_is_rounded_for_readability(reporter):
    _run(reporter, _result(confidence=0.95123456))

    assert _artifact(reporter, "results.json")["steps"][0]["confidence"] == 0.951


# ── Performance ───────────────────────────────────────────────────────────────

def test_the_average_step_duration_ignores_skipped_steps(reporter):
    """
    A skipped step consumed no time. Including it in the denominator would make
    a heavily conditional workflow look faster per step than it is.
    """
    _run(reporter, _result("passed", duration_ms=100), _result("skipped"), _result("skipped"))

    timings = _artifact(reporter, "step_timings.json")
    assert timings["avg_step_duration_ms"] == timings["total_duration_ms"] / 1


def test_a_run_of_only_skipped_steps_reports_a_zero_average(reporter, suite_start):
    _run(reporter, _result("skipped", description="", duration_ms=1.25))

    timings = _artifact(reporter, "step_timings.json")
    assert timings["avg_step_duration_ms"] == 0
    assert timings["total_duration_ms"] == 10
    assert timings["steps"] == [{"num": 1, "name": "click", "duration_ms": 1.25}]
    assert _artifact(reporter, "summary.json")["success_rate"] == 1.0


def test_mixed_statuses_keep_their_timing_and_report_rows(reporter, suite_start):
    reporter.run_options = {"show": True}
    _run(
        reporter,
        _result("passed", "first", duration_ms=0.75),
        _result("skipped", "", duration_ms=1.5),
        _result("failed", "third", duration_ms=2.25),
        _result("healed", "fourth", duration_ms=3.5),
        suite="workflows/mixed.json",
    )

    timings = _artifact(reporter, "step_timings.json")
    assert type(timings["total_duration_ms"]) is int
    assert timings["total_duration_ms"] == 10
    assert timings["avg_step_duration_ms"] == 10 / 3
    assert timings["steps"] == [
        {"num": 1, "name": "first", "duration_ms": 0.75},
        {"num": 2, "name": "click", "duration_ms": 1.5},
        {"num": 3, "name": "third", "duration_ms": 2.25},
        {"num": 4, "name": "fourth", "duration_ms": 3.5},
    ]

    summary = _artifact(reporter, "summary.json")
    assert summary["suite"] == "mixed"
    assert summary["started_at"] == suite_start.isoformat()
    assert summary["total_duration_ms"] == 10
    assert summary["total_steps"] == 4
    assert (summary["passed"], summary["failed"], summary["skipped"]) == (1, 1, 1)
    assert summary["success_rate"] == 1 / 2

    metadata = _artifact(reporter, "metadata.json")
    assert metadata["test_name"] == "sd_smoke"
    assert metadata["suite_name"] == "mixed"
    assert metadata["browser"] == "firefox"
    assert metadata["headless"] is False
    assert metadata["step_count"] == 4
    assert metadata["total_duration_ms"] == 10
    assert metadata["run_options"] == {"show": True}

    results = _artifact(reporter, "results.json")
    assert [
        (step["num"], step["description"], step["action"], step["status"], step["duration_ms"])
        for step in results["steps"]
    ] == [
        (1, "first", "click", "passed", 0.75),
        (2, "click", "click", "skipped", 1.5),
        (3, "third", "click", "failed", 2.25),
        (4, "fourth", "click", "healed", 3.5),
    ]


def test_every_step_appears_in_the_timings_including_skipped_ones(reporter):
    """
    The average excludes them; the per-step list does not. A reader looking for
    step 2 should find it rather than an off-by-one gap.
    """
    _run(reporter, _result("passed"), _result("skipped"), _result("passed"))

    assert [s["num"] for s in _artifact(reporter, "step_timings.json")["steps"]] == [1, 2, 3]


# ── The cross-test summary ────────────────────────────────────────────────────

def test_finishing_a_suite_refreshes_the_cross_test_summary(reporter, tmp_path):
    _run(reporter, _result("passed"), _result("failed"))

    rollup = json.loads(
        (tmp_path / "reports" / "summary" / "all_tests_summary.json").read_text()
    )
    assert rollup["total_tests"] == 1
    assert rollup["total_passed"] == 1
    assert rollup["total_failed"] == 1


def test_the_returned_message_points_at_the_report(reporter):
    reporter.start_suite("s.json")
    reporter.record_step(_result())

    message = reporter.finish_suite()

    assert str(reporter.manager.current_test_dir) in message


def test_snapshot_preserves_fill_at_neutral_selector(tmp_path):
    value = token_hex(18)
    step = StepConfig(action="fill", element={"css": "#entry"}, input_value=value)
    reporter = ReportReporter(reports_base=str(tmp_path), test_name="privacy")
    directory = reporter.open()
    try:
        reporter.save_flow("privacy", [step])
        snapshot = (directory / "flow.json").read_text(encoding="utf-8")
        exposed = value in snapshot
        assert not exposed, "flow.json exposed the fill value"
        assert "#entry" in snapshot
        unchanged = step.input_value == value
        assert unchanged, "snapshot changed the execution value"
    finally:
        reporter.release()


def test_cli_masks_runtime_saucedemo_password_in_console_and_run_log(
    tmp_path, monkeypatch, capsys,
):
    import logging
    from types import SimpleNamespace

    from poms.saucedemo import config
    from stepper import cli
    from stepper.bootstrap import pipeline
    from stepper.engine.interfaces import ExecutionContext
    from stepper.engine.reporter.redact import MASK
    from stepper.sites.saucedemo.pages.login_action import SDLoginPage

    value = token_hex(18)
    monkeypatch.setenv("STEPPER_HOME", str(tmp_path))
    monkeypatch.setenv("STEPPER_DEBUG", "1")
    monkeypatch.setattr(config, "load_settings", lambda: SimpleNamespace(
        base_url="http://localhost", username="tester", password=value,
    ))
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    original_level = root.level

    selector = "[data-test='password']"
    seen = []

    async def fill(css, original):
        if "password" in css:
            seen.append(original)
            raise RuntimeError(f"readonly at {css}, attempted {original!r}")

    async def goto(url, *, wait_until):
        logging.getLogger(__name__).warning("Preparing site login with %r", value)

    driver = SimpleNamespace(
        goto=goto, wait_for_selector=AsyncMock(),
        locator_count=AsyncMock(return_value=0), fill=fill,
    )
    action = SDLoginPage.SDLoginAction()
    monkeypatch.setattr(action, "driver_factory", lambda page: driver)

    workflow = tmp_path / "flow.json"
    workflow.write_text('{"steps": [{"action": "sd_login"}]}', encoding="utf-8")
    reporter = ReportReporter(reports_base=str(tmp_path), test_name="privacy")
    directory = reporter.open()

    async def run(**kwargs):
        with pipeline._run_form_scope(), pipeline._tee_logs_to_run_file(reporter):
            result = await action._execute(
                object(), StepConfig(action="sd_login"), None, ExecutionContext(),
            )
            assert result.status == "failed"
            sent_original = bool(seen) and all(original == value for original in seen)
            assert sent_original, "driver received a changed password"
            raise cli.CommandError(f"readonly at {selector}, attempted {value}")

    cli_pipeline = SimpleNamespace(
        _stepper_root=pipeline._stepper_root, RunConfig=pipeline.RunConfig,
        load_env=lambda: None, run=run,
    )
    try:
        assert cli.run_cli(cli_pipeline, ["run", str(workflow)]) == 1
        stderr = capsys.readouterr().err
        assert "Traceback" in stderr
        assert "Preparing site login with" in stderr
        assert f"error: readonly at {selector}" in stderr
        run_log = (directory / "logs" / "run.log").read_text(encoding="utf-8")
        for label, output in (("stderr", stderr), ("run.log", run_log)):
            exposed = value in output
            assert not exposed, label
            assert selector in output
            assert "readonly" in output
            assert MASK in output
        assert type(root.handlers[0].formatter) is logging.Formatter
    finally:
        root.setLevel(original_level)
        reporter.release()


async def test_overlapping_runs_keep_form_values_isolated():
    import asyncio

    from stepper.bootstrap.pipeline import _run_form_scope
    from stepper.engine.reporter.redact import MASK, redact_text, register_form_value

    value = token_hex(18)
    registered = asyncio.Event()
    checked = asyncio.Event()

    async def private_run():
        with _run_form_scope():
            register_form_value(value)
            registered.set()
            await checked.wait()
            masked = redact_text(value) == MASK
            assert masked

    async def unrelated_run():
        await registered.wait()
        with _run_form_scope():
            unchanged = redact_text(value) == value
            assert unchanged
        checked.set()

    await asyncio.gather(private_run(), unrelated_run())
    unchanged = redact_text(value) == value
    assert unchanged


def test_progress_and_results_mask_dynamic_keys_without_losing_entries(reporter):
    from stepper.engine.reporter.redact import MASK, form_scope

    value = token_hex(18)
    result = _result(output={value: 1, MASK: 2, "nested": {value: 3}})
    with form_scope({value}):
        _run(reporter, result)

    progress = _artifact(reporter, "progress.jsonl")
    results = _artifact(reporter, "results.json")["steps"][0]
    for step in (progress, results):
        output = step["output"]
        exposed = value in json.dumps(output)
        assert not exposed, "dynamic key exposed a form value"
        assert output[MASK] == 2
        assert len(output) == 3
        assert 1 in output.values()
        assert output["nested"] == {MASK: 3}
        assert step["status"] == "passed"
    assert result.output[value] == 1


def test_short_fill_values_preserve_action_reason_and_selector():
    from stepper.engine.reporter.redact import MASK, form_scope, redact_output

    with form_scope({"a", "fill"}):
        rendered = redact_output({
            "action": "fill", "status": "failed",
            "error": 'Locator.fill: element is readonly at #data-entry, attempted "a"',
        })

    assert rendered == {
        "action": "fill", "status": "failed",
        "error": f'Locator.fill: element is readonly at #data-entry, attempted "{MASK}"',
    }


def test_cli_overlaps_restore_the_shared_formatter_after_final_exit(monkeypatch):
    import io
    import logging
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from types import SimpleNamespace

    from stepper import cli
    from stepper.engine.reporter.redact import MASK, register_form_value

    formatter = logging.Formatter("%(message)s")
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(formatter)
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [handler])
    first_started, second_started, first_exited = Event(), Event(), Event()
    value = token_hex(18)

    def first(args, pipeline):
        first_started.set()
        assert second_started.wait(5)
        return 0

    def second(args, pipeline):
        register_form_value(value)
        second_started.set()
        assert first_exited.wait(5)
        root.warning("attempted %s", value)
        return 0

    def invoke():
        pipeline = SimpleNamespace(load_env=lambda: None)
        return cli.run_cli(pipeline, ["run", "example.json"])

    def parse(parser, argv):
        return SimpleNamespace(func=first if argv[-1] == "example.json" else second)

    monkeypatch.setattr(cli.argparse.ArgumentParser, "parse_args", parse)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(invoke)
        assert first_started.wait(5)
        b = pool.submit(cli.run_cli, SimpleNamespace(load_env=lambda: None), ["run", "other.json"])
        try:
            assert a.result(timeout=5) == 0
        finally:
            first_exited.set()
        assert b.result(timeout=5) == 0

    exposed = value in stream.getvalue()
    assert not exposed, "overlapping CLI invocation lost redaction"
    assert MASK in stream.getvalue()
    assert handler.formatter is formatter
