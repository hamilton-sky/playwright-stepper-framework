import os
import secrets
import sys
import time

import pytest
from starlette.testclient import TestClient

from stepper.ui.app import create_app

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
NO_BROWSER = lambda *a, **k: ["no browser"]
HAS_BROWSER = lambda *a, **k: []


@pytest.fixture
def env(tmp_path, monkeypatch):
    from stepper.bootstrap import project
    folder, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    monkeypatch.delenv("BROWSER_EXECUTABLE_PATH", raising=False)
    return tmp_path


@pytest.fixture
def secret():
    return secrets.token_urlsafe(32)


@pytest.fixture
def ui(env, secret):
    with TestClient(create_app(port=PORT, token=secret), base_url=ORIGIN,
                    follow_redirects=False) as c:
        c.cookies.set("stepper_ui", secret)
        yield c


@pytest.fixture
def bare(env, secret):
    with TestClient(create_app(port=PORT, token=secret), base_url=ORIGIN,
                    follow_redirects=False) as c:
        yield c


@pytest.fixture
def slow_install(monkeypatch, env):
    """An install that prints a line, then waits for a release file."""
    release = env / "release"
    pidfile = env / "pid"
    script = ("import os,pathlib,sys,time\n"
              f"pathlib.Path({str(pidfile)!r}).write_text(str(os.getpid()))\n"
              "print('first output line', flush=True)\n"
              f"while not pathlib.Path({str(release)!r}).exists(): time.sleep(0.05)\n"
              "print('last output line', flush=True)\n")
    try:
        monkeypatch.setattr("stepper.bootstrap.browser.install_command",
                            lambda: [sys.executable, "-c", script])
    except (ImportError, AttributeError):
        pass        # not built yet: the test then fails on what it asserts about the UI
    yield SimpleNs(release=release, pidfile=pidfile)
    release.write_text("x")


class SimpleNs:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def post(client, **headers):
    return client.post("/browser/install", data={}, headers={"Origin": ORIGIN, **headers})


def wait_for(client, text, seconds=15):
    end = time.time() + seconds
    html = ""
    while time.time() < end:
        html = client.get("/flows").text
        if text in html:
            return html
        time.sleep(0.2)
    return html


# When the browser check for the web domain reports a missing browser, the Flows page shows
# a notice that says so, with an "Install browser" button.
def test_flows_page_shows_the_notice_and_button_when_the_browser_is_missing(ui, monkeypatch):
    monkeypatch.setattr("stepper.domains.web.launch.browser_preflight", NO_BROWSER)
    html = ui.get("/flows").text
    assert "no browser" in html
    assert "Install browser" in html
    assert 'action="/browser/install"' in html
    assert 'role="status"' in html


# When the browser is present, no notice is shown.
def test_flows_page_shows_no_notice_when_the_browser_is_present(ui, monkeypatch):
    monkeypatch.setattr("stepper.domains.web.launch.browser_preflight", NO_BROWSER)
    assert "Install browser" in ui.get("/flows").text      # control: the notice can appear
    monkeypatch.setattr("stepper.domains.web.launch.browser_preflight", HAS_BROWSER)
    html = ui.get("/flows").text
    assert "Install browser" not in html
    assert "/browser/install" not in html


# ... or BROWSER_EXECUTABLE_PATH points at a file that exists.
def test_an_existing_override_shows_no_notice(ui, monkeypatch, env):
    empty = env / "no-browsers"
    empty.mkdir()
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(empty))
    assert "Install browser" in ui.get("/flows").text      # control: the notice can appear
    monkeypatch.setenv("BROWSER_EXECUTABLE_PATH", sys.executable)
    assert "Install browser" not in ui.get("/flows").text


# The button POSTs to /browser/install; without the session cookie, or with a foreign origin,
# it is refused (403) and nothing is started.
def test_post_without_the_cookie_is_refused_and_starts_nothing(bare, ui, slow_install):
    r = post(bare)
    assert r.status_code == 403
    assert not slow_install.pidfile.exists()
    assert post(ui).status_code == 303        # control: the route exists for a signed-in caller


def test_post_with_a_foreign_origin_is_refused_and_starts_nothing(ui, slow_install):
    r = ui.post("/browser/install", data={}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    assert not slow_install.pidfile.exists()
    assert post(ui).status_code == 303        # control: the route exists for a signed-in caller


# A signed-in POST starts the install in the background and redirects (303) to /flows. While
# it runs, the page shows that it is installing and the latest output lines, and reloads
# itself until it ends; then it shows whether it succeeded.
def test_a_signed_in_post_installs_in_the_background_and_the_page_follows_it(
        ui, monkeypatch, slow_install):
    monkeypatch.setattr("stepper.domains.web.launch.browser_preflight", NO_BROWSER)
    r = post(ui)
    assert r.status_code == 303
    assert r.headers["location"] == "/flows"
    html = wait_for(ui, "first output line")
    assert "first output line" in html
    assert "installing" in html.lower()
    assert 'http-equiv="refresh"' in html
    slow_install.release.write_text("x")
    html = wait_for(ui, "nothing-yet-placeholder", seconds=0)
    end = time.time() + 15
    while time.time() < end and 'http-equiv="refresh"' in html:
        time.sleep(0.2)
        html = ui.get("/flows").text
    assert 'http-equiv="refresh"' not in html
    assert "installing" not in html.lower() or "installed" in html.lower()


# When it failed, the page shows the last output lines.
def test_a_failed_install_shows_the_last_output_lines(ui, monkeypatch):
    script = "import sys; print('boom detail line'); sys.exit(4)"
    monkeypatch.setattr("stepper.bootstrap.browser.install_command",
                        lambda: [sys.executable, "-c", script])
    monkeypatch.setattr("stepper.domains.web.launch.browser_preflight", NO_BROWSER)
    assert post(ui).status_code == 303
    html = wait_for(ui, "boom detail line")
    assert "boom detail line" in html
    assert 'http-equiv="refresh"' not in html


# A POST while an install is already running starts no second one (409).
def test_a_second_post_while_running_is_409_and_starts_no_second_process(ui, slow_install):
    assert post(ui).status_code == 303
    wait_for(ui, "first output line")
    assert slow_install.pidfile.exists()
    first_pid = slow_install.pidfile.read_text()
    assert post(ui).status_code == 409
    time.sleep(0.5)
    assert slow_install.pidfile.read_text() == first_pid


# Edge: the UI server stops mid-install: the child is terminated.
def test_stopping_the_ui_terminates_a_running_install(env, secret, slow_install):
    with TestClient(create_app(port=PORT, token=secret), base_url=ORIGIN,
                    follow_redirects=False) as c:
        c.cookies.set("stepper_ui", secret)
        assert post(c).status_code == 303
        end = time.time() + 15
        while time.time() < end and not slow_install.pidfile.exists():
            time.sleep(0.1)
        pid = int(slow_install.pidfile.read_text())
    end = time.time() + 10
    alive = True
    while time.time() < end and alive:
        try:
            os.kill(pid, 0)
            time.sleep(0.2)
        except OSError:
            alive = False
    assert not alive
