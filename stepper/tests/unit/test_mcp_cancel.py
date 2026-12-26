"""
A cancelled call and a lost connection stop the run, over a real `stepper mcp`.

The server is a child process that this test talks to in plain JSON lines, as a client
would. The run's step waits for a minute, so only a stop can end it in time.
"""
from __future__ import annotations

import json
import os
import subprocess  # nosec B404 - the test starts its own server with an argv list
import sys
import threading
import time
from importlib.metadata import version
from pathlib import Path
from queue import Empty, Queue

import pytest

from stepper import agent_api
from stepper.bootstrap import project

pytest.importorskip("mcp")
MCP_MAJOR = int(version("mcp").split(".")[0])

PATCH = """
import asyncio, os
from pathlib import Path
from stepper.domains.noop.actions import NoopActions
notes = Path(os.environ["CANCEL_NOTES"])
async def _execute(self, *args, **kwargs):
    (notes / "waiting").touch()
    await asyncio.sleep(60)
NoopActions.NoopSetAction._execute = _execute
echo = NoopActions.NoopEchoAction._execute
async def after(self, *args, **kwargs):
    (notes / "after").touch()
    return await echo(self, *args, **kwargs)
NoopActions.NoopEchoAction._execute = after
"""
FLOW = {"steps": [
    {"action": "noop_set", "description": "wait", "extra": {"key": "x", "value": 1}},
    {"action": "noop_echo", "description": "after", "extra": {"key": "x"}}]}
ID = "cancel-2026_0001"


class Client:
    def __init__(self, *arguments):
        self.process = subprocess.Popen(  # nosec B603 - our own CLI, fixed arguments
            [sys.executable, "-m", "stepper", "mcp", *arguments], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        self.answers: Queue = Queue()
        threading.Thread(target=self._read, daemon=True).start()
        self.send("initialize", 1, protocolVersion="2025-03-26", capabilities={},
                  clientInfo={"name": "test", "version": "0"})
        self.answer(1)
        self.send("notifications/initialized")

    def _read(self):
        for line in self.process.stdout:
            self.answers.put(json.loads(line))

    def send(self, method, number=None, **params):
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        if number is not None:
            message["id"] = number
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def answer(self, number, seconds=60) -> dict:
        end = time.monotonic() + seconds
        while True:
            try:
                got = self.answers.get(timeout=max(0.01, end - time.monotonic()))
            except Empty:
                raise AssertionError(f"no answer to {number}") from None
            if got.get("id") == number:
                return got

    def call(self, number, tool, **arguments):
        self.send("tools/call", number, name=tool, arguments=arguments)


@pytest.fixture
def notes(tmp_path, monkeypatch):
    home, _ = project.init_project(tmp_path / "proj")
    folder, patches = tmp_path / "notes", tmp_path / "patches"
    folder.mkdir()
    patches.mkdir()
    (patches / "sitecustomize.py").write_text(PATCH, encoding="utf-8")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    monkeypatch.setenv("CANCEL_NOTES", str(folder))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(patches),
                                                      str(project.PACKAGE_ROOT.parent)]))
    return folder


@pytest.fixture(params=[(), ("--job",)], ids=["plain", "job"])
def client(request, notes):
    made = Client(*request.param)
    yield made
    made.process.kill()
    made.process.wait()


def _until(true, seconds=30.0):
    end = time.monotonic() + seconds
    while not (got := true()):
        assert time.monotonic() < end, "it did not happen in time"
        time.sleep(0.05)
    return got


def _start(client, notes):
    client.call(2, "run_flow", name="zz_cancel", flow=FLOW, request_id=ID)
    _until((notes / "waiting").exists, 60)


def _stopped(notes) -> dict:
    """The run's report once it has ended, which has to be long before its minute is up."""
    report = _until(lambda: (r := agent_api.read_run(request_id=ID)).get("running") is False and r,
                    15)
    assert report["status"] == "incomplete" and not (notes / "after").exists()
    assert report["problem"] == "the run was told to stop"
    assert (Path(report["report_dir"]) / "finished.json").exists()
    return report


def test_a_cancelled_call_stops_its_run_and_the_server_goes_on(client, notes):
    _start(client, notes)
    client.send("notifications/cancelled", requestId=2, reason="changed my mind")
    report = _stopped(notes)
    if MCP_MAJOR < 2:
        # Its server answers nothing after any cancelled call: the SDK fails on "Request
        # already responded to". It did so before runs were stopped, too.
        return
    client.call(3, "read_run", run_id=report["run_id"])
    assert report["run_id"] in json.dumps(client.answer(3))
    # The same request is not run again: its first step may have acted.
    client.call(4, "run_flow", name="zz_cancel", flow=FLOW, request_id=ID)
    assert report["run_id"] in json.dumps(client.answer(4))
    assert len(agent_api.list_runs()["runs"]) == 1


def test_a_closed_connection_stops_the_run_and_the_server_ends(client, notes):
    _start(client, notes)
    client.process.stdin.close()
    _stopped(notes)
    client.process.wait(15)
