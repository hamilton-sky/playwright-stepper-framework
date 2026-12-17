"""Report a criterion only after all of its cases and fixture phases ran."""
import json
from collections import defaultdict
from pathlib import Path

import pytest

from stepper.bootstrap import project


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(folder))
    monkeypatch.delenv("STEPPER_RUN_TAG", raising=False)
    return folder


# Expected cases, independent of pytest's collection and their outcomes.
STORIES = {
    "test_workflow_integrity.py": {
        "save_failure": ("first", "replace"),
        "save_success": ("project", "explicit"),
        "report_ownership": ("inherited", "supplied"),
        "missing_match": ("absent-exit", "absent-timeout", "wrong-exit", "wrong-timeout"),
        "inline_timeout": ("inline", "partial", "no-folder", "no-folder-timeout", "refusals", "async"),
    },
    "test_report_accounting.py": {
        "isolation": ("",),
        "mixed_timings": ("",),
        "empty_timings": ("empty", "skipped"),
    },
}
phases = defaultdict(dict)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    outcome = report.outcome
    if report.failed and (call.when != "call" or not call.excinfo.errisinstance(AssertionError)):
        outcome = "error"
    phases[item.path.name, item.name][call.when] = outcome
    return report


def pytest_sessionfinish(session, exitstatus):
    args = {Path(arg).name for arg in session.config.args}
    files = args if args <= STORIES.keys() else STORIES.keys()
    passed, failed, errors = [], [], []
    for file in sorted(files):
        for criterion, cases in STORIES[file].items():
            outcomes = []
            for case in cases:
                name = "test_" + criterion + (f"[{case}]" if case else "")
                results = phases[file, name]
                outcomes.append(results.get("call"))
                if results.get("setup") != "passed" or results.get("teardown") != "passed":
                    errors.append(name)
            if set(outcomes) == {"passed"}:
                passed.append(criterion)
            elif set(outcomes) <= {"passed", "failed"}:
                failed.append(criterion)
            else:
                errors.append(criterion)
    terminal = session.config.pluginmanager.get_plugin("terminalreporter")
    if errors or exitstatus not in (0, 1) or session.testsfailed > sum(
            result.get("call") == "failed" for result in phases.values()):
        session.exitstatus = pytest.ExitCode.INTERRUPTED
        terminal.write_line(f"Acceptance harness error or incomplete cases: {errors} (exit {exitstatus})")
        return
    terminal.write_line("\nFLOW-ACCEPTANCE " + json.dumps({"passed": passed, "failed": failed}))
