"""
finished.json: a run proves it came to its end, or it does not read as passed.

The cases that use `broken_run` start a real `stepper run` through run_flow and breaks
it on purpose: a `sitecustomize.py` on the child's PYTHONPATH patches one method,
so the process that dies or fails is the one a user would have.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from stepper import agent_api
from stepper.bootstrap import project

SECRET = "hunter2-very-secret"  # nosec B105 - a made-up value the test looks for

KILLED_AFTER_SUMMARY = """
import os
from stepper.engine.reporter.run_report_manager import RunReportManager as M
save = M.save_summary
def save_summary(self, summary):
    save(self, summary)
    os._exit(9)
M.save_summary = save_summary
"""

KILLED_BEFORE_CLOSING = """
import os
from stepper.engine.session import NullSession
async def close(self):
    os._exit(9)
NullSession.close = close
"""

CLOSE_FAILS = """
from stepper.engine.session import NullSession
async def close(self):
    raise RuntimeError("the browser would not close")
NullSession.close = close
"""

RESULTS_NOT_SAVED = """
from stepper.engine.reporter.run_report_manager import RunReportManager as M
def save_step_results(self, results):
    raise OSError(28, "No space left on device")
M.save_step_results = save_step_results
"""

GOOD = [{"action": "noop_set", "description": "store", "extra": {"key": "x", "value": 1}},
        {"action": "noop_echo", "description": "say it", "extra": {"key": "x"}}]
FAILING = [GOOD[0], {"action": "noop_echo", "description": "say it",
                     "extra": {"key": "never_stored"}}]


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(folder))
    return folder


@pytest.fixture
def broken_run(home, tmp_path, monkeypatch):
    """Run `steps` for real in a child that `fault` breaks."""
    def run(fault, steps=GOOD):
        patches = tmp_path / "patches"
        patches.mkdir()
        (patches / "sitecustomize.py").write_text(fault, encoding="utf-8")
        monkeypatch.setenv("PYTHONPATH", str(patches))
        return agent_api.run_flow("zz_broken", flow={"steps": steps}, timeout_s=120)
    return run


def _read_everywhere(report) -> set:
    return {report["status"], agent_api.read_run(report["run_id"])["status"],
            agent_api.list_runs()["runs"][0]["status"]}


def test_a_run_that_ends_well_writes_finished_json_and_passes(home):
    got = agent_api.run_flow("zz_fine", flow={"steps": GOOD}, timeout_s=120)
    assert _read_everywhere(got) == {"passed"} and got["problem"] is None
    finished = json.loads((Path(got["report_dir"]) / "finished.json").read_text())
    assert finished["problem"] is None and finished["finished_at"]


@pytest.mark.parametrize("fault", [KILLED_AFTER_SUMMARY, KILLED_BEFORE_CLOSING],
                         ids=["after-summary", "before-closing"])
def test_a_killed_run_is_incomplete_though_every_step_passed(broken_run, fault):
    got = broken_run(fault)
    assert got["exit_code"] == 9 and got["passed"] == 2
    assert _read_everywhere(got) == {"incomplete"}
    assert "finished.json" in got["problem"]


def test_a_session_that_fails_to_close_makes_the_run_incomplete(broken_run):
    got = broken_run(CLOSE_FAILS)
    assert got["exit_code"] == 1 and got["passed"] == 2
    assert _read_everywhere(got) == {"incomplete"}
    assert got["problem"].startswith("RuntimeError: the browser would not close")


def test_the_problem_hides_the_runs_secrets(tmp_path):
    import asyncio
    from stepper.bootstrap import pipeline
    from stepper.engine.reporter.run_report_reporter import RunReportReporter

    class Prepared:
        test_reporter = RunReportReporter(reports_base=str(tmp_path / "r"), test_name="flow")
        form_values = {SECRET}

    class Sessions:
        async def close_all(self):
            raise RuntimeError(f"could not close {SECRET}")

    run = Prepared.test_reporter.open()
    with pytest.raises(RuntimeError):
        asyncio.run(pipeline.close_run(Prepared, Sessions()))
    text = (run / "finished.json").read_text()
    assert "could not close" in text and SECRET not in text


def test_a_failure_after_the_last_step_is_named(broken_run):
    got = broken_run(RESULTS_NOT_SAVED)
    assert got["exit_code"] == 1
    assert _read_everywhere(got) == {"incomplete"}
    assert "No space left on device" in got["problem"]


def test_a_failed_step_stays_failed_with_its_own_error(home, broken_run):
    plain = agent_api.run_flow("zz_plain", flow={"steps": FAILING}, timeout_s=120)
    got = broken_run(CLOSE_FAILS, FAILING)
    assert _read_everywhere(got) == {"failed"}
    assert [f["error"] for f in got["failures"]] == [f["error"] for f in plain["failures"]]
    assert "would not close" in got["problem"] and plain["problem"] is None


@pytest.mark.parametrize("text", ["", "{", "[]", "{}", '{"finished_at": "x"}',
                                  '{"finished_at": "x", "problem": 3}'])
def test_a_half_written_finished_json_proves_nothing(home, text):
    got = agent_api.run_flow("zz_fine", flow={"steps": GOOD}, timeout_s=120)
    (Path(got["report_dir"]) / "finished.json").write_text(text)
    assert agent_api.read_run(got["run_id"])["status"] == "incomplete"
