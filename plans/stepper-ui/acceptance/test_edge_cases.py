"""Edge cases table of spec.md (the rows not already covered by a story's tests)."""
from __future__ import annotations

import json

import pytest

from stepper import agent_api

import ui_support as S


@pytest.fixture
def project(tmp_path, monkeypatch):
    return S.make_project(tmp_path, monkeypatch)


# The same flow started twice at once: each job finds its own run folder by its launch tag.
def test_two_starts_of_one_flow_find_their_own_folders(project):
    a = agent_api.start_run("noop_smoke")
    b = agent_api.start_run("noop_smoke")
    try:
        assert a["started"] and b["started"] and a["tag"] != b["tag"]
        for got in (a, b):
            assert S.wait_for(lambda: got["process"].poll() is not None, 120)
        ra = agent_api.find_run("noop_smoke", a["tag"])
        rb = agent_api.find_run("noop_smoke", b["tag"])
        assert ra and rb and ra != rb
        for rid, got in ((ra, a), (rb, b)):
            launch = json.loads((project / "reports" / rid / "launch.json").read_text())
            assert launch["tag"] == got["tag"]
    finally:
        a["process"].wait(timeout=120)
        b["process"].wait(timeout=120)


# The flow is refused before it starts: job ends not_started with the child's last output lines.
def test_a_refused_run_ends_not_started_with_the_childs_output(tmp_path):
    from stepper.ui.runs import RunQueue
    code = "print('first'); print('refused: the web domain is not ready here')"
    starter = S.Starter(tmp_path, code)
    queue = RunQueue(start=starter, find=S.no_run_yet)
    try:
        queue.submit(["db_web_mixed"])
        assert S.wait_for(lambda: (queue.tick(), not queue.active())[1], 30)
        job = queue.snapshot()[0]
        assert job["state"] == "not_started" and job["run_id"] is None
        assert "refused: the web domain is not ready here" in job["error"]
    finally:
        queue.shutdown()
        starter.cleanup()


# A well-formed name with no such workflow: queued, then not_started with "no workflow named".
def test_an_unknown_workflow_is_queued_then_not_started(project):
    from stepper.ui.runs import RunQueue
    queue = RunQueue()
    try:
        jobs = queue.submit(["no_such_flow_here"])
        assert len(jobs) == 1
        assert S.wait_for(lambda: (queue.tick(), not queue.active())[1], 60)
        job = queue.snapshot()[0]
        assert job["state"] == "not_started" and "no workflow named" in job["error"]
    finally:
        queue.shutdown()


# Once its process ended, a job's state is the run's read_run status.
@pytest.mark.parametrize("progress_only, expected", [(False, "passed"), (True, "incomplete")])
def test_a_job_ends_with_the_status_of_its_run(tmp_path, project, progress_only, expected):
    from stepper.ui.runs import RunQueue
    run = S.write_run(project, "noop_smoke", steps=[S.step_row(1)], finished=not progress_only,
                      progress_only=progress_only)
    starter = S.Starter(tmp_path, "pass")
    queue = RunQueue(start=starter, find=lambda name, tag, **kw: run.name)
    try:
        queue.submit(["noop_smoke"])
        assert S.wait_for(lambda: (queue.tick(), not queue.active())[1], 30)
        job = queue.snapshot()[0]
        assert job["state"] == expected and job["run_id"] == run.name
    finally:
        queue.shutdown()
        starter.cleanup()


# Quit with runs going: the runs are stopped first.
def test_shutdown_stops_every_running_process(tmp_path):
    from stepper.ui.runs import RunQueue
    starter = S.Starter(tmp_path)
    queue = RunQueue(start=starter, find=S.no_run_yet)
    queue.submit(["flow_a", "flow_b"])
    queue.tick()
    assert len(starter.procs) == 2 and queue.active()
    queue.shutdown()
    try:
        for proc in starter.procs:
            assert S.wait_for(lambda p=proc: p.poll() is not None, 15)
        assert queue.active() is False
    finally:
        starter.cleanup()
