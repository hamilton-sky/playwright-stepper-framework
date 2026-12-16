"""`stepper ui`: bind loopback, make the launch token, keep the state file, start and stop."""
from __future__ import annotations

import contextlib
import json
import os
import secrets
import signal
import socket
import subprocess  # nosec B404 - starts our own CLI detached for `stepper ui --open`
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path

from stepper.engine.transport import UrllibTransport

STATE_FILE = "ui.json"
LOG_FILE = "ui.log"
# How long `--open` waits for the server it started in the background. A cold
# first start after an install compiles every module; the wait still ends as
# soon as the child exits.
START_WAIT_S = 60
STOP_WAIT_S = 15
CALL_TIMEOUT_S = 5


def state_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Stepper"
    if sys.platform.startswith("win"):
        appdata = os.environ.get("APPDATA")
        return (Path(appdata) if appdata else Path.home() / "AppData" / "Roaming") / "Stepper"
    configured = os.environ.get("XDG_CONFIG_HOME", "")
    if configured and os.path.isabs(configured):
        return Path(configured) / "stepper"
    return Path.home() / ".config" / "stepper"


def _dir(given) -> Path:
    return Path(given) if given else state_dir()


def read_state(dir=None) -> dict | None:
    try:
        got = json.loads((_dir(dir) / STATE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    ok = isinstance(got, dict) and isinstance(got.get("port"), int) \
        and isinstance(got.get("token"), str)
    return got if ok else None


def _write_state(directory: Path, state: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    tmp = directory / f"{STATE_FILE}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(state))
    os.replace(tmp, directory / STATE_FILE)


def _remove_state(directory: Path, pid: int | None = None) -> None:
    if pid is not None:
        held = read_state(directory)
        if held is None or held.get("pid") != pid:
            return
    with contextlib.suppress(OSError):
        (directory / STATE_FILE).unlink()


def _call(state: dict, method: str, path: str):
    """One request to the server the state file names; None when nothing answers."""
    headers = {"Cookie": f"stepper_ui={state['token']}"}
    body = None
    if method == "POST":
        headers["Origin"] = f"http://127.0.0.1:{state['port']}"
        body = b""
    try:
        return UrllibTransport().send(method, f"http://127.0.0.1:{state['port']}{path}",
                                      headers, body, CALL_TIMEOUT_S)
    except (OSError, ValueError):
        return None


def _health(state: dict | None) -> dict | None:
    """What the server the state file names says about itself; None when nothing answers."""
    if not state:
        return None
    got = _call(state, "GET", "/api/health")
    if got is None or got.status != 200:
        return None
    try:
        body = json.loads(got.body)
    except (ValueError, TypeError):
        return {}
    return body if isinstance(body, dict) else {}


def _healthy(state: dict | None) -> bool:
    return _health(state) is not None


def _project_here() -> str | None:
    """The project this command was started for: STEPPER_HOME, or a stepper.toml at or
    above the current folder."""
    from stepper.bootstrap.project import find_project

    project = find_project()
    return str(project) if project else None


def _install() -> dict:
    """Which Stepper this process runs: its version and where it is installed."""
    from importlib import metadata

    import stepper
    try:
        version = metadata.version("playwright-stepper-framework")
    except metadata.PackageNotFoundError:
        version = "unknown"
    return {"version": version, "install": str(Path(stepper.__file__).resolve().parent)}


def _stale(state: dict) -> bool:
    """A server another Stepper started: an older version, or an environment
    that `pipx upgrade` or a reinstall has since replaced. Such a server keeps
    answering but its static files are gone, so the page comes up unstyled."""
    mine = _install()
    return any(state.get(k) != v for k, v in mine.items())


BUSY = "busy"   # _retire_stale: a server to replace is running flows, so it was left alone


def _retire_stale(directory: Path, state: dict | None) -> dict | str | None:
    """The healthy state to reuse, or None after stopping a server this command
    should replace, or BUSY when that server is running flows.

    Replaced: a server from another install (see _stale), and a server serving a
    different project than the one this command was started for. Only one server
    runs at a time, and without the second rule `stepper ui --open` in a project
    folder silently opened whatever server ran already, even one started in a
    folder with no project, and the Flows page came up empty. A command started
    outside any project still opens whatever runs.
    """
    health = _health(state)
    if health is None:
        return None
    if _stale(state):
        what = f"the Stepper UI of {state.get('version') or 'an older version'}"
    else:
        here = _project_here()
        serves = state.get("project")     # what it found as it started, in its own folder
        if here is None or serves == here:
            return state
        what = f"the Stepper UI serving {serves or 'no project'}"
        if health.get("busy"):
            print(f"{what} on port {state['port']} is running flows, so it was left running.\n"
                  f"This folder's project is {here}. Run this again when they finish, "
                  f"or end it first with `stepper ui --stop`.")
            return BUSY
    print(f"stopping {what} on port {state['port']}")
    stop_ui(state_dir=directory)
    return None


def _code_url(state: dict) -> str | None:
    got = _call(state, "POST", "/api/open-code")
    if got is None or got.status != 200:
        return None
    try:
        return json.loads(got.body)["url"]
    except (ValueError, KeyError, TypeError):
        return None


# ── serve ─────────────────────────────────────────────────────────────────────

def serve(*, port: int = 0, max_parallel: int = 3, open_browser: bool = True,
          state_dir=None) -> int:
    directory = _dir(state_dir)
    kept = _retire_stale(directory, read_state(directory))
    if kept == BUSY:
        return 1
    if kept:
        print("stepper ui is already running; open it with `stepper ui --open`")
        return 1
    try:
        import uvicorn

        from stepper.ui.app import create_app
        from stepper.ui.runs import RunQueue
    except ImportError as exc:
        print(f"the Stepper UI needs {exc.name}: pip install 'playwright-stepper-framework[ui]'")
        return 1

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
    except (OSError, OverflowError) as exc:
        sock.close()
        print(f"cannot listen on 127.0.0.1:{port}: {exc}")
        return 1
    port = sock.getsockname()[1]
    token = secrets.token_urlsafe(32)
    holder: dict = {}
    app = create_app(port=port, token=token, queue=RunQueue(max_parallel),
                     on_quit=lambda: setattr(holder["server"], "should_exit", True))
    holder["server"] = uvicorn_server = uvicorn.Server(
        uvicorn.Config(app, log_level="warning", lifespan="on"))
    pid = os.getpid()

    def announce():
        while not uvicorn_server.started:
            if not starter.is_alive():
                return
            time.sleep(0.05)
        from stepper.bootstrap.project import find_project

        project = find_project()
        state = {"pid": pid, "port": port, "token": token,
                 "project": str(project) if project else None,
                 "started_at": datetime.now().isoformat(timespec="seconds"),
                 **_install()}
        _write_state(directory, state)
        print(f"Stepper is running at http://127.0.0.1:{port}/  (Ctrl-C or `stepper ui --stop` ends it)",
              flush=True)
        if open_browser:
            url = _code_url(state)
            if url:
                webbrowser.open(url)

    starter = threading.current_thread()
    watcher = threading.Thread(target=announce, daemon=True)
    previous = None
    if threading.current_thread() is threading.main_thread():
        previous = signal.signal(signal.SIGTERM, _terminate)
    try:
        watcher.start()
        uvicorn_server.run(sockets=[sock])
    finally:
        sock.close()
        if previous is not None:
            signal.signal(signal.SIGTERM, previous)
        _remove_state(directory, pid)
    return 0


def _terminate(signum, frame):
    raise SystemExit(128 + signum)


# ── open ──────────────────────────────────────────────────────────────────────

def _spawn(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    kwargs: dict = {}
    if os.name == "nt":
        kwargs["creationflags"] = (subprocess.DETACHED_PROCESS
                                   | subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        kwargs["start_new_session"] = True
    with open(directory / LOG_FILE, "ab") as log:
        return subprocess.Popen(  # nosec B603 - our own interpreter running our own CLI
            [sys.executable, "-m", "stepper", "ui", "--no-browser"],
            stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **kwargs)


def _log_tail(directory: Path, lines: int = 10) -> str:
    try:
        return "\n".join((directory / LOG_FILE).read_text(errors="replace").splitlines()[-lines:])
    except OSError:
        return ""


def _show(state: dict) -> int:
    url = _code_url(state)
    if url is None:
        print("the running Stepper server did not give a sign-in address")
        return 1
    print(f"Stepper serves {state.get('project') or 'no project'}: {url.split('?')[0]}")
    webbrowser.open(url)
    return 0


def open_ui(*, state_dir=None, foreground: bool = False) -> int:
    """Open the running server, or start one.

    `foreground` serves in this process instead of a detached child, and only
    returns when the server stops. The macOS launcher app needs it: when an app
    opened from Finder or the Dock exits, macOS ends every process it started,
    the detached child included, so `--open` left a browser tab on a server
    that had just been killed.
    """
    directory = _dir(state_dir)
    state = _retire_stale(directory, read_state(directory))
    if state == BUSY:
        return 1
    if state:
        return _show(state)
    _remove_state(directory)
    if foreground:
        return serve(open_browser=True, state_dir=state_dir)
    child = _spawn(directory)
    deadline = time.monotonic() + START_WAIT_S
    while time.monotonic() < deadline:
        state = read_state(directory)
        if _healthy(state):
            return _show(state)
        if child.poll() is not None:
            break
        time.sleep(0.1)
    print("stepper ui did not start. The end of its log:")
    print(_log_tail(directory) or "(the log is empty)")
    return 1


# ── stop ──────────────────────────────────────────────────────────────────────

def stop_ui(*, state_dir=None) -> int:
    directory = _dir(state_dir)
    state = read_state(directory)
    if state is None or not _healthy(state):
        _remove_state(directory)
        print("stepper ui is not running")
        return 0
    got = _call(state, "POST", "/quit")
    if got is None or got.status != 200:
        print("the running Stepper server refused to quit")
        return 1
    deadline = time.monotonic() + STOP_WAIT_S
    while time.monotonic() < deadline:
        if not _healthy(state):
            _remove_state(directory)
            print("stepper ui stopped")
            return 0
        time.sleep(0.1)
    print("stepper ui did not stop in time")
    return 1
