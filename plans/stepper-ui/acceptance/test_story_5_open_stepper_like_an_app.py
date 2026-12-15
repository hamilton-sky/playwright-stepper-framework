"""Story 5: Open Stepper like an app."""
from __future__ import annotations

import json
import os
import plistlib
import shlex
import socket
import stat
import subprocess  # nosec B404 - the tests start our own CLI
import sys

import pytest

import ui_support as S

LINUX = sys.platform.startswith("linux")


@pytest.fixture
def project(tmp_path, monkeypatch):
    return S.make_project(tmp_path, monkeypatch)


@pytest.fixture
def env(tmp_path, project):
    return S.cli_env(tmp_path, project)


@pytest.fixture
def cleanup(tmp_path, env, project):
    yield
    S.stepper_cli(["ui", "--stop"], env, project)
    state = S.state_file(tmp_path)
    if state.is_file():
        try:
            os.kill(json.loads(state.read_text())["pid"], 9)
        except (OSError, ValueError, KeyError):
            pass


def _state(tmp_path, timeout=45, server=None):
    path = S.state_file(tmp_path)
    S.wait_for(lambda: path.is_file() or (server is not None and server.poll() is not None),
               timeout)
    assert path.is_file(), "no state file (ui.json) appeared"
    return json.loads(path.read_text())


def _alive(pid):
    return not S.pid_gone(pid)


# `stepper ui` starts the server in the foreground and opens the browser.
# (The browser is opened by a platform call the spec does not name: only the foreground
# server and its state file are tested.)
@pytest.mark.skipif(not LINUX, reason="state dir is XDG here")
def test_stepper_ui_runs_in_the_foreground_and_serves(tmp_path, project, env):
    server = subprocess.Popen(  # nosec B603 - our own interpreter running our own CLI
        [sys.executable, "-m", "stepper", "ui", "--no-browser", "--port", "0"],
        env=env, cwd=str(project), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        state = _state(tmp_path, server=server)
        assert state["pid"] == server.pid and server.poll() is None
        assert S.http(state["port"], "/api/health", secret=state["token"])[0] == 200
        assert S.http(state["port"], "/api/health")[0] == 403
        assert oct(stat.S_IMODE(S.state_file(tmp_path).stat().st_mode)) == "0o600"
        assert set(state) >= {"pid", "port", "token", "project", "started_at"}
    finally:
        S.stepper_cli(["ui", "--stop"], env, project)
        server.kill()
        server.wait()
    assert not S.state_file(tmp_path).exists()


# `stepper ui --open` reuses a running server found through the state file, or starts one
# in the background, then opens the browser; `--stop` stops it; Quit stops it too.
@pytest.mark.skipif(not LINUX, reason="state dir is XDG here")
def test_open_starts_a_background_server_then_reuses_it_and_stop_ends_it(
        tmp_path, project, env, cleanup):
    first = S.stepper_cli(["ui", "--open"], env, project)
    assert first.returncode == 0, first.stdout + first.stderr
    state = _state(tmp_path)
    assert _alive(state["pid"])
    assert S.http(state["port"], "/api/health", secret=state["token"])[0] == 200

    again = S.stepper_cli(["ui", "--open"], env, project)
    assert again.returncode == 0
    assert json.loads(S.state_file(tmp_path).read_text())["pid"] == state["pid"]

    stopped = S.stepper_cli(["ui", "--stop"], env, project)
    assert stopped.returncode == 0
    assert S.wait_for(lambda: S.pid_gone(state["pid"]), 20)
    assert not S.state_file(tmp_path).exists()


@pytest.mark.skipif(not LINUX, reason="state dir is XDG here")
def test_the_quit_button_stops_the_server_and_removes_the_state_file(
        tmp_path, project, env, cleanup):
    assert S.stepper_cli(["ui", "--open"], env, project).returncode == 0
    state = _state(tmp_path)
    status, body = S.http(state["port"], "/quit", secret=state["token"], method="POST",
                          data=b"", origin=True)
    assert status == 200 and "Stepper has stopped" in body
    assert S.wait_for(lambda: S.pid_gone(state["pid"]), 20)
    assert S.wait_for(lambda: not S.state_file(tmp_path).exists(), 10)


# Edge: `stepper ui` while one is already running refuses and prints the URL hint.
@pytest.mark.skipif(not LINUX, reason="state dir is XDG here")
def test_a_second_stepper_ui_refuses_and_points_at_open(tmp_path, project, env, cleanup):
    assert S.stepper_cli(["ui", "--open"], env, project).returncode == 0
    state = _state(tmp_path)
    second = S.stepper_cli(["ui", "--no-browser", "--port", "0"], env, project)
    assert second.returncode != 0
    assert "stepper ui --open" in second.stdout + second.stderr
    assert json.loads(S.state_file(tmp_path).read_text())["pid"] == state["pid"]


# Edge: a state file left by a server that died is deleted and a new server starts.
@pytest.mark.skipif(not LINUX, reason="state dir is XDG here")
def test_open_replaces_the_state_file_of_a_dead_server(tmp_path, project, env, cleanup):
    dead = subprocess.Popen([sys.executable, "-c", "pass"])  # nosec B603 - our interpreter
    dead.wait()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    path = S.state_file(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"pid": dead.pid, "port": port, "token": S.new_secret(),
                                "project": str(project), "started_at": "2026-01-01T00:00:00"}))
    got = S.stepper_cli(["ui", "--open"], env, project)
    assert got.returncode == 0, got.stdout + got.stderr
    state = json.loads(path.read_text())
    assert state["pid"] != dead.pid and _alive(state["pid"])
    assert S.http(state["port"], "/api/health", secret=state["token"])[0] == 200


# Edge: --max-parallel 0 or 20 is refused: must be 1 to 8.
@pytest.mark.parametrize("value", ["0", "20"])
def test_max_parallel_outside_1_to_8_is_refused(tmp_path, project, env, value):
    got = S.stepper_cli(["ui", "--no-browser", "--max-parallel", value], env, project)
    assert got.returncode != 0
    assert "1 to 8" in got.stdout + got.stderr
    assert not S.state_file(tmp_path).exists()


# `stepper ui --install-launcher` installs ... a stepper.desktop entry (Linux), ... each
# running `<python> -m stepper ui --open` in the project folder; --uninstall-launcher
# removes what was installed.
@pytest.mark.skipif(not LINUX, reason="installs the Linux entry")
def test_install_launcher_writes_a_desktop_entry_and_uninstall_removes_it(tmp_path, project, env):
    home = tmp_path / "home"
    got = S.stepper_cli(["ui", "--install-launcher"], env, project)
    assert got.returncode == 0, got.stdout + got.stderr
    found = [p for base in (home, tmp_path / "data") for p in base.rglob("stepper.desktop")]
    assert len(found) == 1
    text = found[0].read_text()
    exec_line = next(x for x in text.splitlines() if x.startswith("Exec="))
    assert shlex.split(exec_line[5:])[-4:] == ["-m", "stepper", "ui", "--open"]
    assert str(project) in text
    assert "Icon=" in text
    gone = S.stepper_cli(["ui", "--uninstall-launcher"], env, project)
    assert gone.returncode == 0
    assert not found[0].exists()


# Building the launcher for each platform into a temp folder produces the expected files.
def test_macos_bundle_has_info_plist_and_an_executable(tmp_path):
    from stepper.ui.launcher import build_launcher
    work = tmp_path / "my project"
    work.mkdir()
    dest = tmp_path / "out"
    made = build_launcher("Darwin", dest, python="/opt/py thon/bin/python3", workdir=work)
    assert made and all(p.exists() and dest in p.parents for p in made)
    plists = list(dest.rglob("Info.plist"))
    assert len(plists) == 1 and plists[0].parent.name == "Contents"
    info = plistlib.loads(plists[0].read_bytes())
    assert info["CFBundleName"] == "Stepper"
    assert info["CFBundlePackageType"] == "APPL"
    assert info["CFBundleExecutable"] == "Stepper"
    assert info["CFBundleIdentifier"].count(".") >= 2
    exe = plists[0].parent / "MacOS" / "Stepper"
    assert exe.is_file() and os.access(exe, os.X_OK)
    script = exe.read_text()
    assert "-m stepper ui --open" in script
    assert "/opt/py thon/bin/python3" in script and str(work) in script


def test_linux_desktop_entry_quotes_its_exec(tmp_path):
    from stepper.ui.launcher import build_launcher
    work = tmp_path / "my project"
    work.mkdir()
    dest = tmp_path / "out"
    made = build_launcher("Linux", dest, python="/opt/my py/bin/python3", workdir=work)
    entries = list(dest.rglob("stepper.desktop"))
    assert len(entries) == 1 and entries[0] in made
    lines = entries[0].read_text().splitlines()
    assert lines[0] == "[Desktop Entry]"
    fields = dict(x.split("=", 1) for x in lines if "=" in x)
    assert fields["Type"] == "Application" and fields["Name"] == "Stepper"
    assert shlex.split(fields["Exec"]) == ["/opt/my py/bin/python3", "-m", "stepper", "ui", "--open"]
    assert fields.get("Path") == str(work) or str(work) in entries[0].read_text()
    assert fields.get("Icon")


def test_windows_shortcut_script_names_pythonw_and_the_ico(tmp_path):
    from stepper.ui.launcher import build_launcher
    work = tmp_path / "proj"
    work.mkdir()
    dest = tmp_path / "out"
    made = build_launcher("Windows", dest, python=r"C:\Python312\python.exe", workdir=work)
    assert made and all(p.is_file() and dest in p.parents for p in made)
    text = "\n".join(p.read_text(errors="replace") for p in made)
    assert "pythonw.exe" in text
    assert ".ico" in text
    assert "Stepper.lnk" in text
    assert "-m stepper ui --open" in text
    assert str(work) in text


# Edge: launcher installed twice overwrites its own files, nothing else.
@pytest.mark.parametrize("system", ["Darwin", "Linux", "Windows"])
def test_building_twice_overwrites_its_own_files_and_nothing_else(tmp_path, system):
    from stepper.ui.launcher import build_launcher
    dest = tmp_path / "out"
    dest.mkdir()
    (dest / "keep.txt").write_text("mine")
    kw = dict(python=sys.executable, workdir=tmp_path)
    first = sorted(build_launcher(system, dest, **kw))
    second = sorted(build_launcher(system, dest, **kw))
    assert first and first == second
    assert (dest / "keep.txt").read_text() == "mine"
