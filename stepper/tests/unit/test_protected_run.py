"""
`stepper run NAME --approved FILE` as real processes against a local server: what runs, what
is never loaded, one run at a time, and what the report may not hold.
"""
from __future__ import annotations

import json
import os
import subprocess  # nosec B404 - runs our own CLI
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from stepper import protected
from stepper.bootstrap import project
from stepper.domains.http.fixtures.server import make_handler, Store

SECRET = "CANARY-7731"


def _get(path, method="GET"):
    return {"action": "http_request", "description": "ask", "extra": {"method": method, "path": path}}


def _status(code=200):
    return {"action": "http_assert_status", "description": "status", "extra": {"expected": code}}


def _json(**check):
    return {"action": "http_assert_json", "description": "body", "extra": {"path": "note", **check}}


def _serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def app():
    """An app that counts its requests, holds /slow until told, and answers with a secret."""
    class App(BaseHTTPRequestHandler):
        hits: list = []
        go_on = threading.Event()

        def log_message(self, *args):
            pass

        def do_GET(self):
            self.hits.append(self.path)
            if self.path == "/slow":
                self.go_on.wait(30)
            away = self.path == "/away"
            body = SECRET.encode() if self.path == "/text" else json.dumps({"note": SECRET}).encode()
            self.send_response(302 if away else 200)
            if away:
                self.send_header("Location", "/followed")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = _serve(App)
    App.url = f"http://127.0.0.1:{server.server_port}"
    yield App
    App.go_on.set()
    server.shutdown()
    server.server_close()


@pytest.fixture
def box(tmp_path):
    """Writes the approved file and runs flows from it."""
    class Box:
        folder = tmp_path / "box"
        file = tmp_path / "approved.json"
        cwd = tmp_path

        def approve(self, url, flows, **more):
            self.file.write_text(json.dumps({"version": 1, "base_url": url, "flows": flows,
                                             "folder": str(self.folder), **more}), encoding="utf-8")

        def start(self, name, **env):
            return subprocess.Popen(  # nosec B603 - sys.executable, our own CLI, no shell
                [sys.executable, "-m", "stepper", "run", name, "--approved", str(self.file)],
                cwd=self.cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                encoding="utf-8", errors="replace",
                env={**os.environ, "PYTHONPATH": str(project.PACKAGE_ROOT.parent), **env})

        def run(self, name, **env):
            process = self.start(name, **env)
            return process.communicate(timeout=60)[0], process.returncode

        def runs(self):
            return sorted(p for p in (self.folder / "reports").iterdir() if p.name != "summary")

        def summary(self, name):
            run, = [r for r in self.runs() if f"_{name}_" in r.name]
            return json.loads((run / "summary.json").read_text(encoding="utf-8"))
    return Box()


def _until(true, seconds=20):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it never happened"
        time.sleep(0.05)


def test_an_approved_flow_runs_against_the_todo_fixture(box):
    server = _serve(make_handler(Store()))
    try:
        box.approve(f"http://127.0.0.1:{server.server_port}", {
            "todos": [_get("/todos"), _status(),
                      {"action": "http_assert_json", "description": "none yet",
                       "extra": {"path": "", "length": 0}}],
            "missing": [_get("/todos/99"), _status(200)]})
        out, code = box.run("todos")
        assert code == 0, out
        assert box.summary("todos")["failed"] == 0
        out, code = box.run("missing")
        assert code == 1 and "answered 404, expected 200" in out, out
        assert box.summary("missing")["failed"] == 1
    finally:
        server.shutdown()
        server.server_close()


def test_a_redirect_is_an_answer_and_is_not_followed(box, app):
    box.approve(app.url, {"away": [_get("/away"), _status(302)]})
    out, code = box.run("away")
    assert code == 0, out
    assert app.hits == ["/away"]


def test_nothing_of_a_project_is_loaded(box, app, tmp_path):
    """The flow runs from inside a project, with the reports folder dressed as one too."""
    box.approve(app.url, {"health": [_get("/health"), _status()]})
    assert box.run("health")[1] == 0
    ran = tmp_path / "ran"
    shout = f"open({str(ran)!r}, 'a').write(__file__)\n"
    home = tmp_path / "project"
    for folder in (home, box.folder):
        site = folder / "sites" / "health"
        site.mkdir(parents=True)
        (site / "__init__.py").write_text(shout)
        (site / "config.py").write_text(shout)
        (site / "register.py").write_text(shout + "def register(*a, **k): pass\n")
        (folder / "stepper.toml").write_text("version = 1\n")
        (folder / ".env").write_text("STEPPER_HTTP_BASE_URL=http://127.0.0.1:1\n")
        (folder / "dotenv.py").write_text(shout)
    box.cwd = home
    app.hits.clear()

    out, code = box.run("health", STEPPER_HOME=str(home), STEPPER_HTTP_BASE_URL="http://127.0.0.1:1",
                        http_proxy="http://127.0.0.1:1", HTTP_PROXY="http://127.0.0.1:1")

    assert code == 0, out
    assert app.hits == ["/health"] and not ran.exists()
    assert not (home / "reports").exists()


def test_a_proxy_never_sees_a_request(monkeypatch):
    """Loopback skips a proxy anyway, so this asks about another host."""
    import urllib.request
    from pathlib import Path

    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setenv("STEPPER_HOME", "x")
    monkeypatch.setenv("no_proxy", "")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    protected.settle(protected.Approved("http://app.example", Path("x"), {}, 60, 50, 200))
    assert urllib.request.proxy_bypass("app.example")


def test_a_second_run_is_refused_while_one_is_going(box, app):
    box.approve(app.url, {"slow": [_get("/slow"), _status()], "health": [_get("/health")]})
    first = box.start("slow")
    try:
        _until(lambda: app.hits == ["/slow"])
        out, code = box.run("health")
        assert code == protected.EXIT_BUSY and "another run is going" in out, out
        assert app.hits == ["/slow"]
        app.go_on.set()
        assert first.wait(30) == 0
    finally:
        first.kill()
        first.communicate()
    assert box.run("health")[1] == 0


def test_a_killed_run_does_not_block_the_next_one(box, app):
    box.approve(app.url, {"slow": [_get("/slow")], "health": [_get("/health")]})
    first = box.start("slow")
    _until(lambda: app.hits == ["/slow"])
    first.kill()
    first.communicate()
    out, code = box.run("health")
    assert code == 0, out


@pytest.mark.parametrize("path,check", [
    ("/health", _status(500)), ("/health", _json(equals="x")), ("/health", _json(contains="x")),
    ("/health", _json(length=1)), ("/health", _json(exists=False)), ("/text", _json(equals="x")),
    ("/health", {**_json(equals="x"), "extra": {"path": "gone", "equals": "x"}}),
], ids=["status", "equals", "contains", "length", "exists", "text", "gone"])
def test_what_the_app_answered_is_nowhere(box, app, path, check):
    box.approve(app.url, {"leak": [_get(path), check]})
    out, code = box.run("leak")
    assert code == 1 and ("FAILED" in out or "is not JSON" in out), out
    assert SECRET not in out
    files = [f for f in box.folder.rglob("*") if f.is_file()]
    assert files and not [f for f in files if SECRET.encode() in f.read_bytes()]
    assert not (box.folder / "reports" / "allure-results").exists()


def test_only_the_newest_reports_are_kept(box, app):
    box.approve(app.url, {"health": [_get("/health")]}, keep_runs=2)
    seen = []
    for _ in range(4):
        assert box.run("health")[1] == 0
        seen.append(box.runs()[-1])
        time.sleep(1.1)         # a run's folder is named by the second
    assert box.runs() == seen[-2:]


def test_a_folder_that_holds_something_else_is_refused(box, app):
    old = box.folder / "reports" / "2026-01-01_00-00-00_mine_001"
    old.mkdir(parents=True)
    box.approve(app.url, {"health": [_get("/health")]}, keep_runs=1)
    out, code = box.run("health")
    assert code == 1 and "was not made by protected mode" in out, out
    assert old.is_dir() and app.hits == []


def test_a_flow_that_is_not_in_the_file_is_refused(box, app):
    box.approve(app.url, {"health": [_get("/health")]})
    out, code = box.run("db_smoke")
    assert code == 1 and "not an approved flow" in out, out
    assert app.hits == []
