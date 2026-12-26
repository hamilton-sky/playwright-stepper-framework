"""
A request id: the flow runs once, and a lost answer can be asked for again.

The runs are real `stepper run` processes. A `sitecustomize.py` on their PYTHONPATH
makes the first step leave a mark, so "how often did it run?" is counted in the
world and not in Stepper's own records, and lets a test hold a run while it works.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess  # nosec B404 - the test starts its own server process with an argv list
import sys
import threading
import time
from pathlib import Path

import pytest

from stepper import agent_api, run_requests
from stepper.bootstrap import project

ID = "order-2026_0001"
STEPS = [{"action": "noop_set", "description": "store", "extra": {"key": "x", "value": 1}},
         {"action": "noop_echo", "description": "say it", "extra": {"key": "x"}}]
FLOW = {"steps": STEPS}
FAILING = {"steps": [STEPS[0], {**STEPS[1], "extra": {"key": "never_stored"}}]}

PATCH = """
import os, time, uuid
from pathlib import Path
world = Path({world!r})
if "STEPPER_RUN_TAG" in os.environ:             # the run itself, not a server a test starts
    (world / "started").touch()
    while (world / "hold_start").exists():
        time.sleep(0.02)
from stepper.domains.noop.actions import NoopActions
act = NoopActions.NoopSetAction._execute
async def _execute(self, *args, **kwargs):
    (world / f"acted-{{uuid.uuid4().hex}}").touch()
    while (world / "hold").exists():
        time.sleep(0.02)
    if (world / "die").exists():
        os._exit(9)
    return await act(self, *args, **kwargs)
NoopActions.NoopSetAction._execute = _execute
"""


class World:
    def __init__(self, folder: Path):
        self.folder = folder

    def acted(self) -> int:
        return len(list(self.folder.glob("acted-*")))

    def set(self, name: str) -> None:
        (self.folder / name).touch()

    def clear(self, name: str) -> None:
        (self.folder / name).unlink(missing_ok=True)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A project of its own, and what the runs did outside Stepper."""
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    folder, patches = tmp_path / "world", tmp_path / "patches"
    folder.mkdir()
    patches.mkdir()
    (patches / "sitecustomize.py").write_text(PATCH.format(world=str(folder)), encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(patches))
    made = World(folder)
    yield made
    made.clear("hold")
    made.clear("hold_start")


def _run(request_id=ID, flow=FLOW, **kw):
    return agent_api.run_flow("zz_request", flow=flow, request_id=request_id,
                              **{"timeout_s": 120, **kw})


def _until(true, seconds=60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = true()
        if found:
            return found
        time.sleep(0.02)
    raise AssertionError("it did not happen in time")


def _saved_files():
    return list((project.reports_dir() / ".requests").glob("*.json"))


# ── the same id again ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("flow, status", [(FLOW, "passed"), (FAILING, "failed")])
def test_the_same_request_twice_runs_once_and_answers_with_the_first_report(world, flow, status):
    first = _run(flow=flow)
    again = _run(flow=flow)
    assert world.acted() == 1
    assert first["status"] == again["status"] == status
    assert "repeated" not in first and again["repeated"] is True and again["ran"] is True
    for key in ("run_id", "exit_code", "timed_out", "steps", "failures", "request_id"):
        assert again[key] == first[key], key


def test_text_an_object_and_a_step_list_are_the_same_request(world):
    first = _run()
    for flow in (json.dumps(FLOW), STEPS):
        assert _run(flow=flow)["run_id"] == first["run_id"]
    assert world.acted() == 1


def test_the_same_request_at_the_same_moment_starts_one_run(world):
    world.set("hold")
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(_run())) for _ in range(6)]
    for t in threads:
        t.start()
    _until(lambda: len(answers) == 5)
    assert {a["code"] for a in answers} == {"request_running"}
    _until(world.acted)
    late = _run()                                    # its run has a folder by now
    assert late["ran"] is False and late["run_id"] == agent_api.list_runs()["runs"][0]["run_id"]
    world.clear("hold")
    for t in threads:
        t.join(60)
    assert world.acted() == 1 and sum(a["ran"] for a in answers) == 1


def test_a_run_that_stopped_halfway_is_not_run_again(world):
    world.set("die")
    first = _run()
    assert first["status"] == "incomplete"
    world.clear("die")
    again = _run()
    assert again["ran"] is False and again["code"] == "request_incomplete"
    assert again["run_id"] == first["run_id"] and world.acted() == 1
    assert _run("another-request")["status"] == "passed"


def test_a_run_whose_report_was_deleted_is_not_run_again(world):
    first = _run()
    assert agent_api.delete_run(first["run_id"])["deleted"]
    again = _run()
    assert again["code"] == "report_gone" and world.acted() == 1
    assert "deleted" in agent_api.read_run(request_id=ID)["error"]


# ── something else under the same id ──────────────────────────────────────────

@pytest.mark.parametrize("change", [
    {"flow": FAILING}, {"variables": {"a": "2"}}, {"variables": None}, {"heal": 1},
    {"heal_cache": False}, {"viewport": "390x844"}, {"timeout_s": 60},
    {"env": {"STEPPER_DB_PATH": "x"}}, {"screenshots": "failures"}, {"slow_mo_ms": 5},
], ids=lambda c: "-".join(c))
def test_the_same_id_with_anything_else_is_refused(world, change):
    first = _run(variables={"a": "1"})
    again = _run(**{"variables": {"a": "1"}, **change})
    assert again["ran"] is False and again["code"] == "request_differs"
    assert again["run_id"] == first["run_id"] and world.acted() == 1


def test_the_same_id_for_another_flow_name_is_refused(world):
    _run()
    again = agent_api.run_flow("zz_other", flow=FLOW, request_id=ID, timeout_s=120)
    assert again["code"] == "request_differs" and world.acted() == 1


@pytest.mark.parametrize("bad", ["", "short", "a" * 65, "../../../etc", "with space", "abcdefgh\n",
                                 "ééééééééé", 12345678, ["abcdefgh"]])
def test_a_bad_id_is_refused_and_saves_nothing(world, bad):
    got = _run(bad)
    assert got["ran"] is False and got["code"] == "bad_request_id" and "8 to 64" in got["error"]
    assert "8 to 64" in agent_api.read_run(request_id=bad)["error"]
    assert world.acted() == 0 and _saved_files() == []


def test_a_request_cannot_send_its_run_to_another_project(world, tmp_path):
    """Its report would be out of reach, and the same id would act a second time."""
    other, _ = project.init_project(tmp_path / "other")
    for _ in range(2):
        assert _run(env={"STEPPER_HOME": str(other)})["code"] == "bad_request"
    assert world.acted() == 0


# ── nothing started ───────────────────────────────────────────────────────────

def test_a_request_that_cannot_be_saved_starts_nothing(world, monkeypatch):
    def full(*_):
        raise OSError(28, "No space left on device")
    with monkeypatch.context() as patch:
        patch.setattr(agent_api, "_replace_file", full)
        got = _run()
    assert got["ran"] is False and got["code"] == "request_not_saved" and "No space" in got["error"]
    assert world.acted() == 0 and agent_api.list_runs()["runs"] == []
    assert _run()["status"] == "passed"


def test_a_requests_folder_that_cannot_be_made_starts_nothing(world):
    project.reports_dir().mkdir(parents=True, exist_ok=True)
    (project.reports_dir() / ".requests").write_text("in the way")
    assert _run()["code"] == "request_not_saved" and world.acted() == 0


@pytest.mark.parametrize("refused", [
    {"variables": ["x"]}, {"flow": {"steps": [{"action": "nope", "description": "x"}]}},
    {"allow_domains": ["web"]}])
def test_an_id_whose_run_never_opened_its_folder_can_be_used_again(world, refused):
    assert _run(**refused)["ran"] is False
    got = _run()
    assert got["status"] == "passed" and "repeated" not in got and world.acted() == 1


def test_an_id_left_by_a_server_that_died_before_its_run_opened_a_folder(world, monkeypatch):
    request = run_requests.Request(project.reports_dir(), ID)
    request.hold()
    request.save_new("zz_request", {})
    waiting = agent_api.read_run(request_id=ID)
    assert waiting["running"] is True and "not opened its folder yet" in waiting["error"]
    request.release()                                # what the OS does when the server dies
    monkeypatch.setattr(run_requests, "START_GRACE_S", 0)
    stopped = agent_api.read_run(request_id=ID)
    assert stopped["running"] is False and "can be used again" in stopped["error"]
    assert _run()["status"] == "passed" and world.acted() == 1


def test_a_damaged_request_is_not_run_again(world):
    _run()
    _saved_files()[0].write_text('{"request_id": "ord')
    assert _run()["code"] == "request_damaged" and world.acted() == 1
    assert "cannot be read" in agent_api.read_run(request_id=ID)["error"]


# ── reading a lost answer ─────────────────────────────────────────────────────

def test_read_run_finds_the_run_of_a_request(world):
    first = _run()
    got = agent_api.read_run(request_id=ID)
    assert got["run_id"] == first["run_id"] and got["status"] == "passed"
    assert got["running"] is False and got["steps"] == first["steps"]


def test_read_run_answers_an_unknown_request_and_two_ids(world):
    assert "no request 'never-sent'" in agent_api.read_run(request_id="never-sent")["error"]
    assert "not both" in agent_api.read_run("x", request_id=ID)["error"]
    assert "error" in agent_api.read_run()


def _server():
    """A process that sends the request and waits, for a test to kill."""
    code = ("import json, sys; from stepper import agent_api; "
            "agent_api.run_flow('zz_request', flow=json.loads(sys.argv[1]), "
            "request_id=sys.argv[2], timeout_s=120)")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(
        [str(project.PACKAGE_ROOT.parent), os.environ["PYTHONPATH"]])}
    return subprocess.Popen([sys.executable, "-c", code, json.dumps(FLOW), ID], env=env)  # nosec B603


@pytest.mark.skipif(os.name == "nt", reason="kills a server with a POSIX signal")
def test_a_server_killed_while_its_run_starts_does_not_free_the_id(world):
    """No folder exists yet, so only the lock the run inherited says that it may still act."""
    world.set("hold_start")
    server = _server()
    try:
        _until((world.folder / "started").exists)
        server.send_signal(signal.SIGKILL)
        server.wait(30)
        assert agent_api.list_runs()["runs"] == []
        assert agent_api.read_run(request_id=ID)["running"] is True
        assert _run()["code"] == "request_running"
    finally:
        world.clear("hold_start")
        server.kill()
    _until(lambda: agent_api.read_run(request_id=ID)["running"] is False)
    _run()
    assert world.acted() <= 1


@pytest.mark.skipif(os.name == "nt", reason="kills a server with a POSIX signal")
def test_a_run_whose_server_died_is_found_and_not_repeated(world):
    """The server is killed while the run works; its run still holds the request."""
    world.set("hold")
    server = _server()
    try:
        _until(world.acted)
        server.send_signal(signal.SIGKILL)
        server.wait(30)
        going = agent_api.read_run(request_id=ID)
        assert going["running"] is True and going["status"] == "incomplete"
        refused = _run()
        assert refused["code"] == "request_running" and refused["run_id"] == going["run_id"]
    finally:
        world.clear("hold")
        server.kill()
    # Today such a run breaks at its next console line, because its reader is gone (Stage C).
    # Whether it finished or not, the id must never act twice.
    done = _until(lambda: (r := agent_api.read_run(request_id=ID))["running"] is False and r)
    again = _run()
    assert again["run_id"] == done["run_id"] and world.acted() == 1
    assert again.get("code") == ("request_incomplete" if done["status"] == "incomplete" else None)


def test_a_server_that_died_before_noting_the_end_still_finds_the_run(world, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(run_requests.Request, "save_end", lambda self, report: None)
        first = _run()
    again = _run()
    assert again["repeated"] is True and again["run_id"] == first["run_id"]
    assert again["exit_code"] is None and world.acted() == 1
    assert agent_api.delete_run(first["run_id"])["deleted"]
    assert _run()["code"] == "report_gone" and world.acted() == 1


# ── what is stored ────────────────────────────────────────────────────────────

def test_a_saved_request_holds_no_variable(world):
    _run(variables={"password": "hunter2-very-secret", "city": "Haifa"})
    text = "".join(p.read_text() for p in (project.reports_dir() / ".requests").iterdir())
    assert "zz_request" in text
    for never in ("hunter2", "password", "Haifa", "city"):
        assert never not in text


def test_requests_older_than_30_days_go_when_a_later_one_is_saved(world):
    _run()
    folder = project.reports_dir() / ".requests"
    old = time.time() - 31 * 24 * 3600
    for path in folder.iterdir():
        os.utime(path, (old, old))
    held = run_requests.Request(project.reports_dir(), "still-running")
    held.hold()
    held.save_new("zz_request", {})
    os.utime(held.path, (old, old))
    _run("a-later-request")
    names = {json.loads(p.read_text())["request_id"] for p in folder.glob("*.json")}
    assert names == {"still-running", "a-later-request"}
    assert len(list(folder.glob("*.lock"))) == 2
    held.release()


def test_without_a_request_id_nothing_is_saved_and_nothing_is_added(world):
    got = agent_api.run_flow("zz_request", flow=FLOW, timeout_s=120)
    assert not (project.reports_dir() / ".requests").exists()
    assert not {"request_id", "repeated", "running"} & set(got)
    assert not {"request_id", "repeated", "running"} & set(agent_api.read_run(got["run_id"]))
