"""
start_run / find_run: a run started without waiting, and found again by its tag.

run_flow blocks until the run ends and finds the folder by diffing the reports
folder by flow name, which cannot tell two runs of one flow apart. start_run
gives each run a tag the child writes into launch.json, so find_run can.
"""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from stepper import agent_api
from stepper.bootstrap import project


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A project folder for the run to write into, so no report lands in the checkout."""
    folder, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(folder))
    return folder


def _find(name, tag, wait_s=60):
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        found = agent_api.find_run(name, tag)
        if found:
            return found
        time.sleep(0.2)
    return None


def test_start_run_returns_at_once_and_the_run_is_found_by_its_tag(home):
    began = time.monotonic()
    got = agent_api.start_run("noop_smoke")
    elapsed = time.monotonic() - began
    try:
        assert got["started"] is True and got["flow"] == "noop_smoke"
        assert elapsed < 1.0, "start_run must not wait for the run"
        assert got["process"].pid > 0
        assert len(got["tag"]) == 32 and got["output_path"]
    finally:
        got["process"].wait(timeout=120)
        Path(got["output_path"]).unlink()
    run_id = _find("noop_smoke", got["tag"])
    assert run_id, "find_run names the folder whose launch.json holds the tag"
    assert agent_api.read_run(run_id)["status"] == "passed"


def test_two_runs_at_once_each_find_their_own_folder(home):
    first = agent_api.start_run("noop_smoke")
    second = agent_api.start_run("noop_smoke")
    for got in (first, second):
        got["process"].wait(timeout=120)
        Path(got["output_path"]).unlink()
    assert first["tag"] != second["tag"]
    one, two = _find("noop_smoke", first["tag"]), _find("noop_smoke", second["tag"])
    assert one and two and one != two


def test_find_run_is_none_for_an_unknown_tag_or_flow(home):
    assert agent_api.find_run("noop_smoke", "0" * 32) is None
    assert agent_api.find_run("nope_nope", "0" * 32) is None


@pytest.mark.parametrize("kwargs, words", [
    ({"name": "nope_nope"}, "no workflow"),
    ({"name": "noop_smoke", "env": {"PATH": "/nowhere"}}, "may not set"),
    ({"name": "noop_smoke", "variables": ["x"]}, "object"),
    ({"name": "noop_smoke", "heal": 9}, "heal"),
    ({"name": "noop_smoke", "allow_domains": ["db"]}, "does not run"),
])
def test_start_run_refuses_without_starting_a_process(home, kwargs, words):
    got = agent_api.start_run(**kwargs)
    assert got["started"] is False and words in got["error"]
    assert "process" not in got


def test_a_size_is_one_viewports_run_marked_with_the_callers_group(home, monkeypatch):
    import subprocess
    seen = {}

    def popen(cmd, **kwargs):
        seen.update(cmd=cmd, env=kwargs["env"])

    monkeypatch.setattr(subprocess, "Popen", popen)
    got = agent_api.start_run("sd_smoke_test", size="phone", size_group="g1")
    Path(got["output_path"]).unlink()
    assert seen["cmd"][-2:] == ["--viewports", "phone"] and seen["env"]["STEPPER_SIZE_GROUP"] == "g1"
