"""The job-mode fixture must leave reports in the inherited project alone."""

import pytest

from stepper.bootstrap import project

from .test_job_mode import tidy_reports as tidy_reports

SENTINEL = b"another caller's report\x00\xff"


@pytest.fixture
def unrelated_run(tmp_path, monkeypatch):
    home, _ = project.init_project(tmp_path / "inherited")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    run = home / "reports" / "2026-12-14_15-28-03_other_flow_001"
    yield run
    assert run.is_dir(), "job-mode teardown removed an unrelated run"
    assert (run / "run.lock").is_file()
    assert (run / "sentinel").read_bytes() == SENTINEL


def test_job_reports_use_a_private_project(request, unrelated_run, tmp_path):
    # Start the real fixture after the inherited home is set so its teardown runs first.
    request.getfixturevalue("tidy_reports")
    unrelated_run.mkdir()
    (unrelated_run / "run.lock").touch()
    (unrelated_run / "sentinel").write_bytes(SENTINEL)

    active_reports = project.reports_dir()
    assert not active_reports.is_relative_to(unrelated_run.parent.parent)
    assert active_reports.is_relative_to(tmp_path)
    assert active_reports.is_dir()
