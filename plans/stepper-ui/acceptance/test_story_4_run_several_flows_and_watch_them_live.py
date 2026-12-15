"""Story 4: Run several flows and watch them live."""
from __future__ import annotations

import json
import os

import pytest

from stepper import agent_api

import ui_support as S

POST = {"headers": {"Origin": S.ORIGIN}, "follow_redirects": False}


@pytest.fixture
def project(tmp_path, monkeypatch):
    return S.make_project(tmp_path, monkeypatch)


@pytest.fixture
def starter(tmp_path):
    s = S.Starter(tmp_path)
    yield s
    s.cleanup()


def _queue(starter, **kw):
    from stepper.ui.runs import RunQueue
    return RunQueue(kw.pop("max_parallel", 3), start=starter, find=S.no_run_yet, **kw)


def _states(queue):
    return [j["state"] for j in queue.snapshot()]


# POST /runs with one or more `flow` fields queues one run per flow and redirects to /live.
def test_post_runs_queues_one_run_per_flow_and_redirects_to_live(project):
    q = S.FakeQueue()
    client, _ = S.build(queue=q)
    r = client.post("/runs", data=[("flow", "db_smoke"), ("flow", "noop_smoke")], **POST)
    assert r.status_code == 303 and r.headers["location"].endswith("/live")
    assert [n for batch in q.submitted for n in batch] == ["db_smoke", "noop_smoke"]


def test_post_runs_with_one_flow(project):
    q = S.FakeQueue()
    client, _ = S.build(queue=q)
    r = client.post("/runs", data={"flow": "db_smoke"}, **POST)
    assert r.status_code == 303 and q.submitted == [["db_smoke"]]


# At most --max-parallel (default 3) run at once; the rest wait as `queued`.
def test_at_most_three_run_at_once_by_default_and_the_rest_wait(starter):
    from stepper.ui.runs import RunQueue
    q = RunQueue(start=starter, find=S.no_run_yet)
    q.submit(["flow_a", "flow_b", "flow_c", "flow_d", "flow_e"])
    for _ in range(3):
        q.tick()
    assert sorted(_states(q)) == ["queued", "queued", "running", "running", "running"]
    assert len(starter.calls) == 3
    assert q.active() is True
    q.shutdown()


def test_max_parallel_is_respected_and_a_finished_run_frees_a_slot(starter):
    q = _queue(starter, max_parallel=1)
    q.submit(["flow_a", "flow_b"])
    q.tick()
    assert sorted(_states(q)) == ["queued", "running"]
    first = starter.procs[0]
    first.kill()
    first.wait()
    S.wait_for(lambda: (q.tick(), len(starter.calls) == 2)[1], 15)
    assert starter.calls == ["flow_a", "flow_b"]
    q.shutdown()


# GET /live shows every queued, running and recently finished run, each as a
# <section data-job=... data-state=...> with a Stop form for a queued or running job ...
# Its steps are an <ol> of <li data-step="<num>" data-state="..."> ...
def _live_with_one_line(project, state="running", lines=1):
    run = S.write_run(project, "noop_smoke", steps=[S.step_row(i + 1) for i in range(lines)],
                      finished=False, progress_only=True)
    q = S.FakeQueue([S.job("j1", "noop_smoke", state, run.name)], active=True)
    return S.build(queue=q)[0].get("/live")


def test_live_page_marks_passed_running_and_waiting_steps(project):
    assert len(agent_api.read_flow("noop_smoke")["flow"]["steps"]) == 3
    r = _live_with_one_line(project)
    assert r.status_code == 200
    assert S.sections(r.text) == {"j1": "running"}
    assert S.li_states(r.text) == {"1": "passed", "2": "running", "3": "waiting"}
    assert "<ol" in r.text


def test_live_page_has_a_stop_form_for_a_running_job(project):
    r = _live_with_one_line(project)
    forms = [t for t in S.tags(r.text, "form") if S.attr(t, "action") == "/jobs/j1/stop"]
    assert len(forms) == 1 and (S.attr(forms[0], "method") or "").lower() == "post"


def test_a_queued_job_shows_every_step_waiting_with_a_stop_form(project):
    q = S.FakeQueue([S.job("j1", "noop_smoke", "queued", None)], active=True)
    r = S.build(queue=q)[0].get("/live")
    assert S.sections(r.text) == {"j1": "queued"}
    assert S.li_states(r.text) == {"1": "waiting", "2": "waiting", "3": "waiting"}
    assert 'action="/jobs/j1/stop"' in r.text


def test_a_failed_step_keeps_its_status(project):
    run = S.write_run(project, "noop_smoke", finished=False, progress_only=True,
                      steps=[S.step_row(1), S.step_row(2, "failed", error="boom")])
    q = S.FakeQueue([S.job("j1", "noop_smoke", "running", run.name)], active=True)
    r = S.build(queue=q)[0].get("/live")
    assert S.li_states(r.text)["2"] == "failed"
    assert S.li_states(r.text)["3"] == "running"


def test_a_job_that_is_not_running_has_no_running_step_and_no_stop_form(project):
    run = S.write_run(project, "noop_smoke", finished=False, progress_only=True,
                      steps=[S.step_row(1)])
    q = S.FakeQueue([S.job("j1", "noop_smoke", "stopped", run.name)])
    r = S.build(queue=q)[0].get("/live")
    assert S.sections(r.text) == {"j1": "stopped"}
    assert S.li_states(r.text) == {"1": "passed", "2": "waiting", "3": "waiting"}
    assert "/jobs/j1/stop" not in r.text


def test_live_page_lists_every_job(project):
    q = S.FakeQueue([S.job("j1", "noop_smoke", "queued"), S.job("j2", "db_smoke", "queued"),
                     S.job("j3", "noop_smoke", "not_started", error="no workflow named 'x'")])
    r = S.build(queue=q)[0].get("/live")
    assert S.sections(r.text) == {"j1": "queued", "j2": "queued", "j3": "not_started"}


# GET /live/stream is a text/event-stream that sends the current state first, then every
# new step, and ends with an `end` event once no run is queued or running.
class _Progressing(S.FakeQueue):
    """Starts with one step on disk; each tick lands another, the third ends the run."""

    def __init__(self, run):
        super().__init__([S.job("j1", "noop_smoke", "running", run.name)], active=True)
        self.run, self.ticks = run, 0

    def tick(self):
        self.ticks += 1
        rows = [S.step_row(i) for i in range(1, min(self.ticks + 1, 3) + 1)]
        (self.run / "progress.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        if self.ticks >= 2:
            self.jobs[0]["state"] = "incomplete"
            self._active = False


def test_the_stream_sends_state_first_then_steps_then_end(project):
    run = S.write_run(project, "noop_smoke", steps=[S.step_row(1)], finished=False,
                      progress_only=True)
    q = _Progressing(run)
    client, _ = S.build(queue=q)
    with client:
        r = S.read_stream(client)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    events = S.parse_sse(r.text)
    assert events[0][0] == "state"
    assert [j["job_id"] for j in events[0][1]["jobs"]] == ["j1"]
    assert events[-1] == ("end", {})
    assert [n for n, _ in events].count("end") == 1
    assert S.step_nums(events, "j1") == {1, 2, 3}


def test_the_stream_of_an_idle_server_is_state_then_end(project):
    client, _ = S.build(queue=S.FakeQueue([], active=False))
    with client:
        events = S.parse_sse(S.read_stream(client).text)
    assert [n for n, _ in events] == ["state", "end"]
    assert events[0][1] == {"jobs": []}


# EventSource reconnects after end: a reconnect gets the full state again.
def test_a_reconnect_after_end_gets_the_full_state_again(project):
    run = S.write_run(project, "noop_smoke", steps=[S.step_row(1), S.step_row(2), S.step_row(3)])
    q = S.FakeQueue([S.job("j1", "noop_smoke", "passed", run.name)], active=False)
    client, _ = S.build(queue=q)
    with client:
        first = S.parse_sse(S.read_stream(client).text)
        second = S.parse_sse(S.read_stream(client).text)
    for events in (first, second):
        assert events[0][0] == "state" and events[-1][0] == "end"
        assert S.step_nums(events, "j1") == {1, 2, 3}


# POST /jobs/<job_id>/stop stops a running run (its process and children) or drops a
# queued one; the run shows as `stopped`, and its report keeps the steps that finished.
@pytest.mark.skipif(os.name != "posix", reason="process groups")
def test_stop_kills_a_running_run_and_its_children(tmp_path):
    pidfile = tmp_path / "grandchild.pid"
    starter = S.Starter(tmp_path, S.TREE, [str(pidfile)])
    try:
        q = _queue(starter)
        q.submit(["flow_a"])
        q.tick()
        assert S.wait_for(pidfile.is_file, 20)
        grandchild = int(pidfile.read_text())
        job_id = q.snapshot()[0]["job_id"]
        assert q.stop(job_id) is True
        assert S.wait_for(lambda: starter.procs[0].poll() is not None, 15)
        assert S.wait_for(lambda: S.pid_gone(grandchild), 15), "the child's child survived"
        q.tick()
        assert q.snapshot()[0]["state"] == "stopped"
        assert q.active() is False
    finally:
        starter.cleanup()


def test_stop_drops_a_queued_job_that_never_starts(starter):
    q = _queue(starter, max_parallel=1)
    q.submit(["flow_a", "flow_b"])
    q.tick()
    queued = next(j for j in q.snapshot() if j["state"] == "queued")
    assert q.stop(queued["job_id"]) is True
    q.tick()
    states = {j["flow"]: j["state"] for j in q.snapshot()}
    assert states["flow_b"] == "stopped"
    assert starter.calls == ["flow_a"]
    q.shutdown()


def test_the_stop_route_redirects_to_live(project):
    q = S.FakeQueue([S.job("j1", "noop_smoke", "running")])
    r = S.build(queue=q)[0].post("/jobs/j1/stop", **POST)
    assert r.status_code == 303 and r.headers["location"].endswith("/live")
    assert q.stopped == ["j1"]


def test_stopping_a_run_keeps_the_steps_that_finished_in_its_report(project):
    run = S.write_run(project, "noop_smoke", finished=False, progress_only=True,
                      steps=[S.step_row(1), S.step_row(2)])
    got = agent_api.read_run(run.name)
    assert [s["num"] for s in got["steps"]] == [1, 2] and got["status"] == "incomplete"


# Starting db_smoke and noop_smoke together, both runs' steps arrive over the stream,
# each run ends `passed`, and the stream ends.
def test_db_smoke_and_noop_smoke_together_arrive_over_the_stream_and_pass(project):
    from stepper.ui.runs import RunQueue
    queue = RunQueue()
    client, _ = S.build(queue=queue)
    try:
        with client:
            r = client.post("/runs", data=[("flow", "db_smoke"), ("flow", "noop_smoke")], **POST)
            assert r.status_code == 303
            stream = S.read_stream(client, timeout=240)
        events = S.parse_sse(stream.text)
        assert events[-1][0] == "end"
        flows = {j["flow"]: j["job_id"] for name, d in events if name == "state"
                 for j in d["jobs"]}
        assert set(flows) == {"db_smoke", "noop_smoke"}
        final = S.final_states(events)
        for flow, job_id in flows.items():
            expected = len(agent_api.read_flow(flow)["flow"]["steps"])
            assert S.step_nums(events, job_id) == set(range(1, expected + 1)), flow
            assert final[job_id] == "passed", flow
    finally:
        queue.shutdown()
