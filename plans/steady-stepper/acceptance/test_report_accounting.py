"""Observe the real job fixture after teardown and read the reporter's files."""
import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from stepper.engine.interfaces import StepConfig, StepResult
from stepper.engine.reporter.run_report_reporter import RunReportReporter


# - [ ] **Test isolation** (`isolation`, new). Each job-mode test that launches a child writes to
# a private temporary project. A valid unrelated run folder, lock and sentinel contents created in
# the inherited temporary project during fixture use survive teardown. Inline, refusal, allowlist
# and bundle assertions remain effective.
def test_isolation(home, tmp_path):
    # Use an independent pytest session so assertions run *after* fixture teardown.
    probe = tmp_path / "test_probe.py"
    probe.write_text('''
import json
from pathlib import Path

import pytest

from stepper import agent_api
from stepper.bootstrap import project
from stepper.tests.unit.test_job_mode import tidy_reports

outer = project.reports_dir()


@pytest.mark.parametrize("number", [1, 2])
def test_probe(tidy_reports, number):
    active = project.reports_dir()
    answer = agent_api.run_flow("zz_steady_job", flow={"steps": [
        {"action": "noop_set", "description": "store", "extra": {"key": "x", "value": 1}}
    ]}, timeout_s=120, bundle=True)
    observation = {"reports": str(active), "answer": answer}
    Path(__file__).with_name(f"{number}.json").write_text(json.dumps(observation))
    neighbor = outer / f"2026-12-14_15-28-03_other_flow_{number:03}"
    neighbor.mkdir()
    (neighbor / "run.lock").write_bytes(b"running")
    (neighbor / "sentinel").write_bytes(b"unrelated")
''', encoding="utf-8")
    # Keep the probe's pytest summary separate from the acceptance run's summary.
    probe_log = tmp_path / "probe.log"
    try:
        with probe_log.open("wb") as log:
            subprocess.run([sys.executable, "-m", "pytest", "-q", str(probe)],
                           check=True, timeout=270, stdout=log, stderr=subprocess.STDOUT)
    except subprocess.SubprocessError as error:
        error.add_note(probe_log.read_text(encoding="utf-8", errors="replace"))
        raise
    active = []
    surviving = []
    for number in (1, 2):
        observed = json.loads((tmp_path / f"{number}.json").read_text())
        active.append(Path(observed["reports"]).resolve())
        answer = observed["answer"]
        assert answer["ran"] and answer["status"] == "passed" and answer["flow"] == "zz_steady_job"
        run = Path(answer["report_dir"])
        assert run.parent == active[-1]
        assert Path(answer["artifacts"][0]["path"]) == run / "report.zip"
        neighbor = home / "reports" / f"2026-12-14_15-28-03_other_flow_{number:03}"
        files = {f.name: f.read_bytes() for f in neighbor.glob("*") if f.is_file()}
        surviving.append((files.get("run.lock"), files.get("sentinel")))
    assert surviving == [(b"running", b"unrelated")] * 2
    assert home / "reports" not in active and active[0] != active[1]


def check_suite(tmp_path, rows, *, average, counts, rate):
    reporter = RunReportReporter(reports_base=str(tmp_path), test_name="steady")
    start = datetime(2026, 12, 14, 15, 28, 3)
    with patch("stepper.engine.reporter.run_report_reporter.datetime") as clock:
        clock.now.return_value = start
        reporter.start_suite("examples/accounting.json")
        for action, description, status, duration in rows:
            step = StepConfig(action=action, description=description)
            reporter.record_step(StepResult(step=step, status=status, duration_ms=duration))
        clock.now.return_value = start + timedelta(microseconds=10750)
        reporter.finish_suite()

    run = reporter.manager.current_test_dir

    def read(filename):
        return json.loads((run / filename).read_text(encoding="utf-8"))

    timings = read("step_timings.json")
    summary = read("summary.json")
    results = read("results.json")
    metadata = read("metadata.json")
    assert timings["total_duration_ms"] == 10
    assert timings["avg_step_duration_ms"] == average
    assert timings["steps"] == [
        {"num": n, "name": description or action, "duration_ms": duration}
        for n, (action, description, _, duration) in enumerate(rows, 1)]
    assert (summary["passed"], summary["skipped"], summary["failed"]) == counts
    assert summary["success_rate"] == rate
    assert summary["total_duration_ms"] == metadata["total_duration_ms"] == 10
    assert summary["total_steps"] == metadata["step_count"] == len(rows)
    assert summary["suite"] == metadata["suite_name"] == "accounting"
    assert summary["started_at"] == start.isoformat()
    assert metadata["test_name"] == "steady"
    assert metadata["browser"] == "chromium" and metadata["headless"] is True
    assert all(data["test_id"] == run.name for data in (timings, summary, results, metadata))
    assert results["steps"] == [
        {"num": n, "action": action, "description": description or action, "status": status,
         "duration_ms": duration, "confidence": 0.0, "error": "", "skip_reason": "",
         "screenshots": [], "output": None}
        for n, (action, description, status, duration) in enumerate(rows, 1)]


# - [ ] **Mixed timings** (`mixed_timings`, existing). For 10.75 ms elapsed with passed, skipped,
# failed and healed steps, the on-disk total is 10 ms and the average is exactly `10 / 3`. Every
# timing row keeps its one-based number, description or action fallback and actual step duration
# in order. Status counts, success rate (1/2), suite stem, metadata and results stay unchanged.
def test_mixed_timings(tmp_path):
    rows = [("noop_set", "first", "passed", 0.75),
            ("noop_echo", "", "skipped", 1.5),
            ("noop_set", "third", "failed", 2.25),
            ("noop_echo", "fourth", "healed", 3.5)]
    check_suite(tmp_path, rows, average=10 / 3, counts=(1, 1, 1), rate=1 / 2)


# - [ ] **Empty timings** (`empty_timings`, existing). Empty and all-skipped suites have an
# average of zero. Elapsed time is retained, the success rate is 1.0 and every skipped step still
# appears in the timings.
@pytest.mark.parametrize("skipped", [False, True], ids=["empty", "skipped"])
def test_empty_timings(tmp_path, skipped):
    rows = [("noop_set", "skipped", "skipped", 1.25),
            ("noop_echo", "", "skipped", 2.5)] if skipped else []
    check_suite(tmp_path, rows, average=0, counts=(0, len(rows), 0), rate=1.0)
