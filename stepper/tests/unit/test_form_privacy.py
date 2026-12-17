"""Run-level form privacy regressions."""

from secrets import token_hex

from stepper.engine.interfaces import StepConfig
from stepper.engine.reporter.run_report_reporter import RunReportReporter


def test_snapshot_masks_fill_at_neutral_selector(tmp_path):
    value = token_hex(18)
    step = StepConfig(action="fill", element={"css": "#entry"}, input_value=value)
    reporter = RunReportReporter(reports_base=str(tmp_path), test_name="privacy")
    directory = reporter.open()
    try:
        reporter.save_flow("privacy", [step])
        snapshot = (directory / "flow.json").read_text(encoding="utf-8")
        exposed = value in snapshot
        assert not exposed, "flow.json exposed the fill value"
        assert "#entry" in snapshot
        assert bool(step.input_value == value), "snapshot changed the execution value"
    finally:
        reporter.release()
