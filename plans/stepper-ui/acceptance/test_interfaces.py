"""Interfaces: the routes' answers, the headers, agent_api.start_run / find_run, server helpers."""
from __future__ import annotations

import json
import os
import subprocess  # nosec B404 - waits on and inspects a Popen
import sys
import time
from pathlib import Path

import pytest

from stepper import agent_api

import ui_support as S

POST = {"headers": {"Origin": S.ORIGIN}, "follow_redirects": False}


@pytest.fixture
def project(tmp_path, monkeypatch):
    return S.make_project(tmp_path, monkeypatch)


# Every response carries the Content-Security-Policy, nosniff and no-referrer headers.
@pytest.mark.parametrize("path", ["/flows", "/reports", "/live", "/static/app.css",
                                  "/runs/2026-01-01_00-00-00_none_001"])
def test_every_response_carries_the_security_headers(project, path):
    client, _ = S.build()
    r = client.get(path)
    assert r.headers["content-security-policy"] == S.CSP
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"


def test_a_refused_response_carries_them_too(project):
    r = S.build(cookie=False)[0].get("/flows")
    assert r.status_code == 403
    assert r.headers["content-security-policy"] == S.CSP


# GET / is a 303 to /flows.
def test_root_redirects_to_flows(project):
    r = S.build()[0].get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/flows"


# GET /api/health answers {"ok": true, "pid": int, "project": str or null}.
def test_health_names_the_project(project):
    body = S.build()[0].get("/api/health").json()
    assert body["ok"] is True and body["pid"] == os.getpid()
    assert Path(body["project"]).resolve() == project.resolve()


def test_health_without_a_project_says_null(tmp_path, monkeypatch):
    import stepper.bootstrap.project as proj
    monkeypatch.delenv("STEPPER_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(proj, "is_source_checkout", lambda: False)
    body = S.build(stepper_root=None)[0].get("/api/health").json()
    assert body["ok"] is True and body["project"] is None


# POST /api/open-code answers {"url": "http://127.0.0.1:<port>/?code=<code>"}; the code
# opens the page once.
def test_open_code_gives_a_url_whose_code_works_once(project):
    from starlette.testclient import TestClient
    client, secret = S.build()
    r = client.post("/api/open-code", **POST)
    assert r.status_code == 200
    url = r.json()["url"]
    assert url.startswith(f"http://127.0.0.1:{S.PORT}/?code=")
    code = url.split("code=", 1)[1]
    fresh = TestClient(client.app, base_url=S.ORIGIN, follow_redirects=False)
    first = fresh.get(f"/?code={code}")
    assert first.status_code == 303 and f"stepper_ui={secret}" in first.headers["set-cookie"]
    assert TestClient(client.app, base_url=S.ORIGIN).get(f"/?code={code}").status_code == 403


# POST /quit stops runs, answers a "Stepper has stopped" page, then exits.
def test_quit_stops_the_runs_then_exits(project):
    q = S.FakeQueue([S.job("j1", "noop_smoke", "running")], active=True)
    calls: list[str] = []

    def on_quit():
        calls.append("exit")
        q.events.append("exit")

    client, _ = S.build(queue=q, on_quit=on_quit)
    r = client.post("/quit", **POST)
    assert r.status_code == 200 and "Stepper has stopped" in r.text
    assert S.wait_for(lambda: calls, 10), "on_quit was not called"
    assert q.shutdowns == 1 and q.events == ["shutdown", "exit"]


# Stop on a finished or unknown job: 404, nothing else happens.
def test_stop_of_an_unknown_job_is_404(project):
    q = S.FakeQueue()
    q.stop_result = False
    assert S.build(queue=q)[0].post("/jobs/nope/stop", **POST).status_code == 404


def test_stop_of_a_finished_job_is_404_with_the_real_queue(tmp_path, project):
    from stepper.ui.runs import RunQueue
    starter = S.Starter(tmp_path, "print('done')")
    queue = RunQueue(start=starter, find=S.no_run_yet)
    try:
        queue.submit(["flow_a"])
        assert S.wait_for(lambda: (queue.tick(), not queue.active())[1], 30)
        job_id = queue.snapshot()[0]["job_id"]
        client, _ = S.build(queue=queue)
        assert client.post(f"/jobs/{job_id}/stop", **POST).status_code == 404
        assert client.post("/jobs/unknown/stop", **POST).status_code == 404
    finally:
        queue.shutdown()
        starter.cleanup()


# POST /runs: 400 bad name; 429 queue full. Nothing queued either way.
def test_post_runs_answers_400_for_a_bad_name_and_queues_nothing(project):
    from stepper.ui.runs import RunQueue
    starter = S.Starter(project)
    queue = RunQueue(start=starter, find=S.no_run_yet)
    client, _ = S.build(queue=queue)
    try:
        for data in ([("flow", "db_smoke"), ("flow", "a/b")], [("flow", "../x")], [],
                     [("flow", f"flow_{i:02d}") for i in range(21)]):
            r = client.post("/runs", data=data, **POST)
            assert r.status_code == 400, data
        assert queue.snapshot() == [] and starter.calls == []
    finally:
        queue.shutdown()
        starter.cleanup()


def test_twenty_names_in_one_post_are_accepted(project):
    q = S.FakeQueue()
    client, _ = S.build(queue=q)
    r = client.post("/runs", data=[("flow", f"flow_{i:02d}") for i in range(20)], **POST)
    assert r.status_code == 303 and len(q.submitted[0]) == 20


def test_post_runs_answers_429_past_fifty_jobs_and_queues_nothing(project):
    from stepper.ui.runs import RunQueue
    starter = S.Starter(project)
    queue = RunQueue(1, start=starter, find=S.no_run_yet)
    client, _ = S.build(queue=queue)
    try:
        for batch in range(2):
            names = [("flow", f"flow_{batch}{i:02d}") for i in range(20)]
            assert client.post("/runs", data=names, **POST).status_code == 303
        assert len(queue.snapshot()) == 40
        r = client.post("/runs", data=[("flow", f"flow_9{i:02d}") for i in range(20)], **POST)
        assert r.status_code == 429
        assert len(queue.snapshot()) == 40
    finally:
        queue.shutdown()
        starter.cleanup()


# RunQueue.submit raises ValueError for a malformed name and QueueFull past max_queued.
def test_run_queue_submit_refuses_a_malformed_name(tmp_path):
    from stepper.ui.runs import RunQueue
    starter = S.Starter(tmp_path)
    queue = RunQueue(start=starter, find=S.no_run_yet)
    for bad in (["a/b"], ["ok_name", "Bad Name"], [""], ["../etc"]):
        with pytest.raises(ValueError):
            queue.submit(bad)
    assert queue.snapshot() == [] and queue.active() is False


def test_run_queue_submit_raises_queue_full_and_queues_nothing(tmp_path):
    from stepper.ui.runs import QueueFull, RunQueue
    starter = S.Starter(tmp_path)
    queue = RunQueue(1, start=starter, find=S.no_run_yet, max_queued=2)
    try:
        queue.submit(["flow_a", "flow_b"])
        with pytest.raises(QueueFull):
            queue.submit(["flow_c", "flow_d", "flow_e"])
        assert len(queue.snapshot()) == 2
        assert {"job_id", "flow", "state", "run_id", "error"} <= set(queue.snapshot()[0])
    finally:
        queue.shutdown()
        starter.cleanup()


# agent_api.start_run: returns at once with the Popen; output to a file; own session.
def test_start_run_returns_at_once_and_find_run_finds_the_folder(project):
    t0 = time.monotonic()
    got = agent_api.start_run("noop_smoke")
    try:
        assert got["started"] is True and got["flow"] == "noop_smoke"
        assert S.HEX32.match(got["tag"])
        proc = got["process"]
        assert isinstance(proc, subprocess.Popen)
        assert proc.stdout is None and proc.stderr is None, "output goes to a file, not a pipe"
        assert time.monotonic() - t0 < 5
        assert S.wait_for(lambda: proc.poll() is not None, 120)
        assert proc.returncode == 0
        assert Path(got["output_path"]).is_file()
        run_id = agent_api.find_run("noop_smoke", got["tag"])
        assert run_id and run_id.endswith("_noop_smoke_001")
        assert json.loads((project / "reports" / run_id / "launch.json").read_text()) \
            == {"tag": got["tag"]}
        assert agent_api.read_run(run_id)["status"] == "passed"
        assert agent_api.find_run("noop_smoke", S.new_secret()) is None
        assert agent_api.find_run("db_smoke", got["tag"]) is None
    finally:
        got["process"].wait(timeout=120)


@pytest.mark.skipif(os.name != "posix", reason="a new session on POSIX")
def test_start_run_child_leads_its_own_session(project):
    got = agent_api.start_run("noop_smoke")
    try:
        assert got["started"] is True
        assert os.getpgid(got["process"].pid) == got["process"].pid != os.getpgid(0)
    finally:
        got["process"].wait(timeout=120)


def test_start_run_refuses_like_run_flow(project):
    got = agent_api.start_run("no_such_flow_here")
    assert got["started"] is False and "no workflow named" in got["error"]
    bad_env = agent_api.start_run("noop_smoke", env={"PATH": "/x"})
    assert bad_env["started"] is False and "may not set" in bad_env["error"]


# stepper/ui/server.py: state_dir, read_state.
def test_state_dir_follows_xdg_config_home(tmp_path, monkeypatch):
    if not sys.platform.startswith("linux"):
        pytest.skip("XDG is the Linux location")
    from stepper.ui import server
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    assert server.state_dir() == tmp_path / "cfg" / "stepper"
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert server.state_dir() == tmp_path / ".config" / "stepper"


def test_read_state_returns_the_file_or_none(tmp_path):
    from stepper.ui import server
    assert server.read_state(tmp_path) is None
    state = {"pid": 1, "port": 2, "token": S.new_secret(), "project": None, "started_at": "now"}
    (tmp_path / "ui.json").write_text(json.dumps(state))
    assert server.read_state(tmp_path) == state
