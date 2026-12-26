"""
`stepper mcp --approved FILE`: its three tools, what a run gets and what a client is told.

Most of it needs no `mcp` package and calls the functions behind the tools. The tests at the
end talk to a real server.
"""
from __future__ import annotations

import json
import os
import subprocess  # nosec B404 - the test starts its own server with an argv list
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from stepper import agent_api, cli, protected
from stepper.bootstrap import project

SECRET = "CANARY-7731"
ID = "protected-0001"


def _get(path):
    return {"action": "http_request", "description": f"ask {path}",
            "extra": {"method": "GET", "path": path}}


def _status(code=200):
    return {"action": "http_assert_status", "description": "status", "extra": {"expected": code}}


@pytest.fixture
def app():
    class App(BaseHTTPRequestHandler):
        hits: list = []
        go_on = threading.Event()

        def log_message(self, *args):
            pass

        def do_GET(self):
            self.hits.append(self.path)
            if self.path == "/slow":
                self.go_on.wait(30)
            body = json.dumps({"note": SECRET}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), App)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    App.url = f"http://127.0.0.1:{server.server_port}"
    yield App
    App.go_on.set()
    server.shutdown()
    server.server_close()


@pytest.fixture
def approve(app, tmp_path):
    def write(flows=None, **more):
        path = tmp_path / "approved.json"
        path.write_text(json.dumps({
            "version": 1, "base_url": app.url, "folder": str(tmp_path / "box"),
            "flows": flows or {"health": [_get("/health"), _status()],
                               "broken": [_get("/health"), _status(500)],
                               "slow": [_get("/slow"), _status()]}, **more}), encoding="utf-8")
        return path
    return write


@pytest.fixture
def server(approve, monkeypatch):
    """Start (or restart) what a server is, in this process: its approved file, settled."""
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setenv(project.ENV_VAR, "")
    monkeypatch.setenv("no_proxy", "")
    return lambda **more: protected.start_server(approve(**more))


def _until(true, seconds=20):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it never happened"
        time.sleep(0.05)


# ── a run ─────────────────────────────────────────────────────────────────────

def test_a_run_answers_with_listed_fields_only(server, app, tmp_path):
    approved = server()
    good, bad = protected.run(approved, "health"), protected.run(approved, "broken")
    assert (good["status"], good["exit_code"], bad["status"], bad["exit_code"]) == (
        "passed", 0, "failed", 1)
    assert "answered 200, expected 500" in bad["steps"][1]["error"]
    for told in (good, bad, protected.read_run(approved, bad["run_id"])):
        assert set(told) <= set(protected._ANSWER_KEYS) | {"steps"}
        assert all(set(step) <= set(protected._STEP_KEYS) for step in told["steps"])
        assert SECRET not in json.dumps(told)
        assert str(tmp_path) not in json.dumps(told)


def test_by_hand_and_through_the_server_say_the_same(server, approve):
    approved = server()
    for name in ("health", "broken"):
        told = protected.run(approved, name)
        done = subprocess.run(  # nosec B603 - sys.executable, our own CLI, no shell
            [sys.executable, "-m", "stepper", "run", name, "--approved", str(approve())],
            capture_output=True, timeout=60,
            env={**os.environ, "PYTHONPATH": str(project.PACKAGE_ROOT.parent)})
        by_hand = agent_api._run_dirs(agent_api._STEPPER_ROOT)
        run = next(r.name for r in by_hand if f"_{name}_" in r.name and r.name != told["run_id"])
        same = protected.read_run(approved, run)
        assert done.returncode == told["exit_code"]
        assert same["status"] == told["status"]
        assert ([(s["action"], s["status"]) for s in same["steps"]]
                == [(s["action"], s["status"]) for s in told["steps"]])


def test_a_run_gets_only_the_environment_it_needs(server, monkeypatch):
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", SECRET)
    monkeypatch.setenv("PYTHONSTARTUP", SECRET)
    monkeypatch.setenv("STEPPER_HTTP_BASE_URL", "http://127.0.0.1:1")
    approved = server()
    _cmd, env, cwd = protected.command(approved, "health")
    assert SECRET not in env.values()
    assert set(env) <= set(protected._ENV_KEPT) | {"STEPPER_HOME", "PYTHONIOENCODING", "PYTHONPATH"}
    assert cwd == str(approved.folder)
    assert protected.run(approved, "health")["status"] == "passed"


def test_another_flow_is_refused(server, app):
    with pytest.raises(protected.Refused, match="not an approved flow"):
        protected.run(server(), "db_smoke")
    assert app.hits == []


def test_a_second_run_is_refused_and_its_request_can_be_sent_again(server, app):
    approved = server()
    first = threading.Thread(target=protected.run, args=(approved, "slow"))
    first.start()
    try:
        _until(lambda: app.hits == ["/slow"])
        with pytest.raises(protected.Busy, match="another run is going"):
            protected.run(approved, "health", ID)
        assert app.hits == ["/slow"]
    finally:
        app.go_on.set()
        first.join(30)
    assert protected.run(approved, "health", ID)["status"] == "passed"


def test_a_run_past_its_time_is_stopped(server):
    told = protected.run(server(time_limit_s=5), "slow")
    assert told["timed_out"] is True and told["status"] == "incomplete"


# ── the file changes ──────────────────────────────────────────────────────────

def test_a_changed_file_stops_every_run_until_a_restart(server, approve, app):
    approved = server()
    approve({"health": [_get("/other")]})
    with pytest.raises(protected.Refused, match="changed since the server started"):
        protected.run(approved, "health")
    approve({"health": [{"action": "db_execute"}]})
    with pytest.raises(protected.Refused, match="changed since the server started"):
        protected.run(approved, "health")
    assert app.hits == []


def test_a_change_just_before_the_run_reads_the_file_is_seen_by_the_run(approve, app, capsys):
    from stepper.bootstrap import pipeline
    path = approve()
    assert cli.run_cli(pipeline, ["run", "health", "--approved", str(path),
                                  "--approved-sha256", "0" * 64]) == 1
    assert "changed since the server started" in capsys.readouterr().err
    assert app.hits == []


def test_a_request_id_runs_once_and_not_again_after_a_change(server, app):
    approved = server()
    first = protected.run(approved, "health", ID)
    again = protected.run(approved, "health", ID)
    assert again["run_id"] == first["run_id"] and again["repeated"] is True
    assert app.hits == ["/health"]

    told = protected.run(server(max_steps=9), "health", ID)

    assert told["ran"] is False and told["code"] == "request_differs"
    assert app.hits == ["/health"]


# ── read_run ──────────────────────────────────────────────────────────────────

def test_a_run_is_found_by_its_request(server):
    approved = server()
    run = protected.run(approved, "health", ID)
    found = protected.read_run(approved, request_id=ID)
    assert (found["run_id"], found["running"]) == (run["run_id"], False)


@pytest.mark.parametrize("run_id", ["../box", "none", None, 7])
def test_a_run_that_is_not_there_is_an_error(server, run_id):
    assert "error" in protected.read_run(server(), run_id)


def test_a_linked_report_is_not_read(server, tmp_path):
    approved = server()
    run = approved.folder / "reports" / protected.run(approved, "health")["run_id"]
    outside = tmp_path / "outside"
    run.rename(outside)
    try:
        run.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("this account may not make symbolic links")
    with pytest.raises(protected.Refused, match="symbolic link"):
        protected.read_run(approved, run.name)

    run.unlink()
    outside.rename(run)
    (run / "logs" / "more").symlink_to(tmp_path / "approved.json")
    with pytest.raises(protected.Refused, match="symbolic link"):
        protected.read_run(approved, run.name)


# ── the command ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("more", [["--job"], ["--show"], ["--allow-domains", "http"]],
                         ids=lambda m: m[0].strip("-"))
def test_the_other_modes_cannot_be_added(approve, capsys, more):
    from stepper.bootstrap import pipeline
    assert cli.run_cli(pipeline, ["mcp", "--approved", str(approve()), *more]) == 1
    assert "cannot be used with --approved" in capsys.readouterr().err


def test_a_server_does_not_start_on_a_wrong_file(approve, capsys):
    from stepper.bootstrap import pipeline
    path = approve({"health": [{**_get("/health"), "retry": 2}], "x": []})
    assert cli.run_cli(pipeline, ["mcp", "--approved", str(path)]) == 1
    said = capsys.readouterr().err
    assert "does not start" in said and "'retry'" in said and "flow name 'x'" in said


# ── a real server ─────────────────────────────────────────────────────────────

class Client:
    def __init__(self, path):
        env = {**os.environ, "PYTHONPATH": str(project.PACKAGE_ROOT.parent)}
        self.process = subprocess.Popen(  # nosec B603 - our own CLI, fixed arguments
            [sys.executable, "-m", "stepper", "mcp", "--approved", str(path)], env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8")
        self.number = 0
        self.ask("initialize", protocolVersion="2025-03-26", capabilities={},
                 clientInfo={"name": "test", "version": "0"})
        self._write({"method": "notifications/initialized"})

    def _write(self, message):
        self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self.process.stdin.flush()

    def ask(self, method, **params):
        self.number += 1
        self._write({"id": self.number, "method": method, "params": params})
        for line in self.process.stdout:
            got = json.loads(line)
            if got.get("id") == self.number:
                return got
        raise AssertionError("the server ended")

    def call(self, tool, **arguments):
        got = self.ask("tools/call", name=tool, arguments=arguments)
        result = got.get("result") or {"isError": True, "content": [{"text": str(got["error"])}]}
        return result.get("isError", False), result["content"][0]["text"]


@pytest.fixture
def client(approve):
    pytest.importorskip("mcp")
    client = Client(approve())
    yield client
    client.process.stdin.close()
    client.process.wait(30)


def test_a_client_sees_three_tools_and_can_use_them(client, app, approve):
    tools = {t["name"]: t["inputSchema"] for t in client.ask("tools/list")["result"]["tools"]}
    assert sorted(tools) == ["list_flows", "read_run", "run_flow"]
    assert sorted(tools["run_flow"]["properties"]) == ["name", "request_id"]

    error, text = client.call("list_flows")
    assert not error and '"health"' in text and "ask /health" in text
    error, text = client.call("run_flow", name="broken")
    assert not error and json.loads(text)["status"] == "failed"
    error, text = client.call("read_run", run_id=json.loads(text)["run_id"])
    assert not error and json.loads(text)["status"] == "failed"

    app.hits.clear()
    for refused in ({"name": "db_smoke"}, {"name": "health", "variables": {"a": 1}},
                    {"name": "health", "flow": {"steps": []}}, {"name": "health", "env": {}}):
        error, text = client.call("run_flow", **refused)
        assert error, refused
    error, _ = client.call("save_flow", name="health", flow={"steps": []})
    assert error
    approve({"health": [_get("/other")]})
    error, text = client.call("run_flow", name="health")
    assert error and "changed since the server started" in text
    assert app.hits == []


def test_a_lost_client_stops_the_run(client, app):
    client._write({"id": 99, "method": "tools/call",
                   "params": {"name": "run_flow", "arguments": {"name": "slow"}}})
    _until(lambda: app.hits == ["/slow"])
    client.process.stdin.close()
    assert client.process.wait(20) is not None
