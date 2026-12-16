"""stepper ui: the server, its state file, --open and --stop."""
from __future__ import annotations

import json
import os
import socket
import stat
import sys
import threading
import time
from pathlib import Path

import pytest

from stepper import cli
from stepper.engine.transport import UrllibTransport
from stepper.ui import server


def _get(state, path, *, method="GET", cookie=True, origin=False):
    headers = {}
    if cookie:
        headers["Cookie"] = f"stepper_ui={state['token']}"
    if origin:
        headers["Origin"] = f"http://127.0.0.1:{state['port']}"
    body = b"" if method == "POST" else None
    return UrllibTransport().send(method, f"http://127.0.0.1:{state['port']}{path}",
                                  headers, body, 10)


@pytest.fixture
def home(tmp_path, monkeypatch):
    project = tmp_path / "proj"
    project.mkdir()
    (project / "stepper.toml").write_text("version = 1\n")
    monkeypatch.setenv("STEPPER_HOME", str(project))
    monkeypatch.chdir(project)
    return tmp_path / "state"


@pytest.fixture
def opened(monkeypatch):
    urls: list[str] = []
    monkeypatch.setattr(server.webbrowser, "open", lambda url, *a, **k: urls.append(url) or True)
    return urls


@pytest.fixture
def running(home, opened):
    box: dict = {}
    thread = threading.Thread(
        target=lambda: box.update(code=server.serve(port=0, state_dir=home)), daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and not (server.read_state(home) and opened):
        time.sleep(0.05)
    state = server.read_state(home)
    assert state, "serve wrote no state file"
    yield state, box, thread
    if thread.is_alive():
        server.stop_ui(state_dir=home)
        thread.join(20)


def test_a_served_instance_writes_a_private_state_file(home, running):
    state, _, _ = running
    if os.name == "posix":
        assert stat.S_IMODE((home / "ui.json").stat().st_mode) == 0o600
    assert set(state) >= {"pid", "port", "token", "project", "started_at"}
    assert state["pid"] == os.getpid()


def test_it_answers_health_on_loopback_only_with_the_cookie(running):
    state, _, _ = running
    assert _get(state, "/api/health", cookie=False).status == 403
    got = _get(state, "/api/health", cookie=True)
    assert got.status == 200 and json.loads(got.body)["ok"] is True


def test_it_listens_on_127_0_0_1_only(running):
    state, _, _ = running
    with socket.socket() as probe:
        probe.settimeout(2)
        assert probe.connect_ex(("127.0.0.1", state["port"])) == 0


def test_the_browser_is_opened_with_a_code_url(running, opened):
    state, _, _ = running
    assert len(opened) == 1
    assert opened[0].startswith(f"http://127.0.0.1:{state['port']}/?code=")


def test_a_second_serve_refuses_and_points_at_open(running, home, capsys):
    state, _, _ = running
    assert server.serve(port=0, state_dir=home, open_browser=False) == 1
    assert "stepper ui --open" in capsys.readouterr().out
    assert server.read_state(home)["pid"] == state["pid"]


def test_open_ui_opens_a_code_the_server_redeems_once(running, home, opened, capsys):
    state, _, _ = running
    opened.clear()
    assert server.open_ui(state_dir=home) == 0
    assert len(opened) == 1 and "/?code=" in opened[0]
    first = UrllibTransport().send("GET", opened[0], {}, None, 10)
    assert first.status == 303 and any(
        k.lower() == "set-cookie" and "stepper_ui=" in v for k, v in first.headers.items())
    assert UrllibTransport().send("GET", opened[0], {}, None, 10).status == 403
    assert "proj" in capsys.readouterr().out


def test_stop_ui_ends_the_server_and_a_second_stop_says_not_running(running, home, capsys):
    state, box, thread = running
    assert server.stop_ui(state_dir=home) == 0
    thread.join(20)
    assert not thread.is_alive() and box["code"] == 0
    assert not (home / "ui.json").exists()
    capsys.readouterr()
    assert server.stop_ui(state_dir=home) == 0
    assert "not running" in capsys.readouterr().out


def test_open_ui_treats_a_dead_port_as_stale_and_deletes_the_state(home, opened, monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    home.mkdir(parents=True)
    (home / "ui.json").write_text(json.dumps({
        "pid": 1, "port": port, "token": os.urandom(8).hex(), "project": None,
        "started_at": "2026-01-01T00:00:00"}))
    spawned: list[Path] = []

    class Dead:
        def poll(self):
            return 1

    monkeypatch.setattr(server, "_spawn", lambda directory: spawned.append(directory) or Dead())
    assert server.open_ui(state_dir=home) == 1
    assert spawned == [home] and not (home / "ui.json").exists() and opened == []


def test_stop_ui_removes_a_stale_state_file(home):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    home.mkdir(parents=True)
    (home / "ui.json").write_text(json.dumps({"pid": 1, "port": port, "token": "x" * 8}))
    assert server.stop_ui(state_dir=home) == 0
    assert not (home / "ui.json").exists()


def test_a_port_in_use_is_a_one_line_error(home, opened, capsys):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        assert server.serve(port=port, state_dir=home, open_browser=False) == 1
    assert len(capsys.readouterr().out.strip().splitlines()) == 1
    assert not (home / "ui.json").exists()


def test_state_dir_follows_the_platform(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    assert server.state_dir() == tmp_path / "cfg" / "stepper"
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative/dir")
    assert server.state_dir() == Path.home() / ".config" / "stepper"
    monkeypatch.setattr(sys, "platform", "darwin")
    assert server.state_dir() == Path.home() / "Library" / "Application Support" / "Stepper"
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    assert server.state_dir() == tmp_path / "roaming" / "Stepper"


def test_read_state_is_none_without_a_readable_file(tmp_path):
    assert server.read_state(tmp_path) is None
    (tmp_path / "ui.json").write_text("{not json")
    assert server.read_state(tmp_path) is None


def test_ui_is_a_command_and_max_parallel_is_one_to_eight(capsys):
    assert "ui" in cli._COMMANDS
    parser = cli.build_parser()
    for bad in ("0", "9"):
        with pytest.raises(SystemExit) as exc:
            parser.parse_args(["ui", "--max-parallel", bad])
        assert exc.value.code == 2
    assert parser.parse_args(["ui", "--max-parallel", "8"]).max_parallel == 8
    with pytest.raises(SystemExit):
        parser.parse_args(["ui", "--open", "--stop"])


def test_open_ui_foreground_serves_in_this_process_when_none_runs(home, opened, monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(server, "_spawn", lambda directory: pytest.fail("spawned a child"))
    monkeypatch.setattr(server, "serve", lambda **kw: calls.append(kw) or 0)
    assert server.open_ui(state_dir=home, foreground=True) == 0
    assert calls == [{"open_browser": True, "state_dir": home}]


def test_open_ui_foreground_opens_a_running_server_without_serving(running, home, opened, monkeypatch):
    monkeypatch.setattr(server, "serve", lambda **kw: pytest.fail("served a second one"))
    opened.clear()
    assert server.open_ui(state_dir=home, foreground=True) == 0
    assert len(opened) == 1 and "/?code=" in opened[0]


def test_the_state_file_names_the_install_that_serves(running):
    state, _, _ = running
    assert state["version"] and state["install"].endswith("stepper")
    assert not server._stale(state)


def test_open_ui_stops_a_server_from_another_install_and_starts_its_own(running, home, opened, monkeypatch):
    state, _, thread = running
    monkeypatch.setattr(server, "_install", lambda: {"version": "9.9.9", "install": "/elsewhere"})
    started: list[dict] = []
    monkeypatch.setattr(server, "serve", lambda **kw: started.append(kw) or 0)
    assert server.open_ui(state_dir=home, foreground=True) == 0
    thread.join(20)
    assert not thread.is_alive(), "the stale server was not stopped"
    assert started == [{"open_browser": True, "state_dir": home}]


def test_health_names_the_project_and_whether_flows_run(running):
    state, _, _ = running
    body = json.loads(_get(state, "/api/health").body)
    assert body["project"] == str(Path(os.environ["STEPPER_HOME"]).resolve())
    assert body["busy"] is False


def _elsewhere(tmp_path, monkeypatch, name="other"):
    other = tmp_path / name
    other.mkdir()
    (other / "stepper.toml").write_text("version = 1\n")
    monkeypatch.setenv("STEPPER_HOME", str(other))
    return other


def test_open_ui_replaces_a_server_that_serves_another_project(running, home, opened,
                                                                  monkeypatch, tmp_path, capsys):
    # The bug: a server started outside the project kept winning, and Flows came up empty.
    state, _, thread = running
    _elsewhere(tmp_path, monkeypatch)
    started: list[dict] = []
    monkeypatch.setattr(server, "serve", lambda **kw: started.append(kw) or 0)
    assert server.open_ui(state_dir=home, foreground=True) == 0
    thread.join(20)
    assert not thread.is_alive(), "the server for the other project was not stopped"
    assert started == [{"open_browser": True, "state_dir": home}]
    assert f"serving {state['project']}" in capsys.readouterr().out


def test_open_ui_leaves_a_server_for_another_project_alone_while_it_runs_flows(
        running, home, opened, monkeypatch, tmp_path, capsys):
    state, _, thread = running
    real = server._health
    monkeypatch.setattr(server, "_health", lambda s: {**(real(s) or {}), "busy": True}
                        if real(s) is not None else None)
    other = _elsewhere(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "serve", lambda **kw: pytest.fail("replaced a busy server"))
    opened.clear()
    assert server.open_ui(state_dir=home, foreground=True) == 1
    assert thread.is_alive() and not opened
    out = capsys.readouterr().out
    assert "running flows" in out and str(other.resolve()) in out and "--stop" in out


def test_open_ui_outside_any_project_still_opens_the_running_server(running, home, opened,
                                                                    monkeypatch, tmp_path):
    _, _, thread = running
    monkeypatch.delenv("STEPPER_HOME")
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    monkeypatch.chdir(nowhere)
    monkeypatch.setattr(server, "serve", lambda **kw: pytest.fail("served a second one"))
    opened.clear()
    assert server.open_ui(state_dir=home) == 0
    assert thread.is_alive() and len(opened) == 1


def test_a_second_serve_for_another_project_replaces_the_first(running, home, opened,
                                                                 monkeypatch, tmp_path):
    _, _, thread = running
    _elsewhere(tmp_path, monkeypatch)
    monkeypatch.setattr(server, "socket", None)      # stop right after deciding to start
    with pytest.raises(AttributeError):
        server.serve(port=0, state_dir=home)
    thread.join(20)
    assert not thread.is_alive()
