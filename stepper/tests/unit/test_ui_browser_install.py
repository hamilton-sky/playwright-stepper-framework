"""The Flows page's "browser missing" notice and the Install browser button behind it."""
import secrets
import sys
import time

import pytest
from starlette.testclient import TestClient

from stepper.bootstrap import project
from stepper.ui.app import create_app
from stepper.ui.browser_install import BrowserInstall

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
PREFLIGHT = "stepper.domains.web.launch.browser_preflight"
INSTALL_COMMAND = "stepper.bootstrap.browser.install_command"


def _missing(*a, **k):
    return ["chromium is not installed (test)"]


def _present(*a, **k):
    return []


def _wait(predicate, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    monkeypatch.delenv("BROWSER_EXECUTABLE_PATH", raising=False)
    return tmp_path


@pytest.fixture
def secret():
    return secrets.token_urlsafe(32)


@pytest.fixture
def ui(home, secret):
    with TestClient(create_app(port=PORT, token=secret), base_url=ORIGIN,
                    follow_redirects=False) as c:
        c.cookies.set("stepper_ui", secret)
        yield c


@pytest.fixture
def bare(home, secret):
    with TestClient(create_app(port=PORT, token=secret), base_url=ORIGIN,
                    follow_redirects=False) as c:
        yield c


@pytest.fixture
def slow(home, monkeypatch):
    """A harmless install: records each start, prints a line, waits for a release file."""
    starts = home / "starts"
    release = home / "release"
    script = ("import pathlib, time\n"
              f"open({str(starts)!r}, 'a').write('x')\n"
              "print('first line', flush=True)\n"
              f"while not pathlib.Path({str(release)!r}).exists(): time.sleep(0.05)\n"
              "print('last line', flush=True)\n")
    monkeypatch.setattr(INSTALL_COMMAND, lambda: [sys.executable, "-c", script])

    class Slow:
        def count(self):
            return len(starts.read_text()) if starts.exists() else 0

        def release(self):
            release.write_text("x")

    handle = Slow()
    yield handle
    handle.release()


def _post(client, **headers):
    return client.post("/browser/install", data={}, headers={"Origin": ORIGIN, **headers})


# ── BrowserInstall on its own ────────────────────────────────────────────────

def test_a_fresh_install_object_is_idle():
    assert BrowserInstall().status() == {"state": "idle", "tail": [], "download": None,
                                         "exit_code": None}


def test_start_runs_once_and_keeps_the_tail(monkeypatch):
    monkeypatch.setattr(INSTALL_COMMAND, lambda: [
        sys.executable, "-c", "[print('line', i) for i in range(50)]"])
    install = BrowserInstall()
    assert install.start() is True
    assert _wait(lambda: install.status()["state"] == "passed")
    status = install.status()
    assert status["exit_code"] == 0
    assert len(status["tail"]) == 30
    assert status["tail"][-1] == "line 49"


def _playwright_log(size="194.3 MiB"):
    """What `playwright install` prints into a pipe, one bar line per 10%."""
    return ["Downloading Chrome for Testing 161.0.8219.4 (playwright chromium v1260) from https://cdn.test/a.zip",
            *(f"|{'■' * n * 8:<80}| {n * 10:3}% of {size}" for n in range(11)),
            "Chrome for Testing 161.0.8219.4 (playwright chromium v1260) downloaded to /cache/chromium-1260"]


def test_progress_lines_collapse_to_the_latest_one():
    install = BrowserInstall()
    heading, *bars, done = _playwright_log()
    for line in [heading, *bars[:5]]:
        install._on_line(line)
    assert install.status()["tail"] == [heading, bars[4]]
    assert install.status()["download"] == {"name": "Chrome for Testing", "percent": 40,
                                            "size": "194.3 MiB"}
    for line in [*bars[5:], done, *_playwright_log("103 MiB")]:
        install._on_line(line)
    tail = install.status()["tail"]
    assert len(tail) == 6                       # heading, last bar, done, for each download
    assert [line for line in tail if "% of" in line] == [bars[10], _playwright_log("103 MiB")[11]]


def test_a_new_download_starts_its_progress_again():
    install = BrowserInstall()
    for line in [*_playwright_log(), "Downloading FFmpeg (playwright ffmpeg v1011) from https://cdn.test/f.zip"]:
        install._on_line(line)
    assert install.status()["download"] == {"name": "FFmpeg", "percent": 0, "size": ""}


def test_a_nonzero_exit_is_failed(monkeypatch):
    monkeypatch.setattr(INSTALL_COMMAND, lambda: [
        sys.executable, "-c", "import sys; print('why'); sys.exit(4)"])
    install = BrowserInstall()
    install.start()
    assert _wait(lambda: install.status()["state"] == "failed")
    assert install.status()["exit_code"] == 4
    assert install.status()["tail"] == ["why"]


def test_start_while_running_returns_false_and_starts_nothing(slow):
    install = BrowserInstall()
    assert install.start() is True
    assert _wait(lambda: install.status()["tail"] == ["first line"])
    assert install.start() is False
    time.sleep(0.2)
    assert slow.count() == 1
    install.stop()


def test_stop_ends_a_running_child(slow):
    install = BrowserInstall()
    install.start()
    assert _wait(lambda: install.status()["state"] == "running" and install.status()["tail"])
    install.stop()
    assert _wait(lambda: install.status()["state"] == "failed")
    assert install.status()["exit_code"] != 0


def test_stop_with_nothing_running_is_harmless():
    BrowserInstall().stop()


def test_a_second_start_after_the_end_runs_again(monkeypatch):
    monkeypatch.setattr(INSTALL_COMMAND, lambda: [sys.executable, "-c", "print('again')"])
    install = BrowserInstall()
    install.start()
    assert _wait(lambda: install.status()["state"] == "passed")
    assert install.start() is True
    assert _wait(lambda: install.status()["state"] == "passed")


# ── the Flows page ───────────────────────────────────────────────────────────

def test_the_notice_and_button_show_when_the_check_reports_a_reason(ui, monkeypatch):
    monkeypatch.setattr(PREFLIGHT, _missing)
    html = ui.get("/flows").text
    assert "chromium is not installed (test)" in html
    assert 'action="/browser/install"' in html
    assert "Install browser" in html
    assert 'role="status"' in html


def test_nothing_shows_when_the_check_reports_none(ui, monkeypatch):
    monkeypatch.setattr(PREFLIGHT, _present)
    html = ui.get("/flows").text
    assert "Install browser" not in html
    assert "/browser/install" not in html


def test_the_notice_shows_on_a_project_with_no_flows(ui, monkeypatch):
    monkeypatch.setattr(PREFLIGHT, _missing)
    monkeypatch.setattr("stepper.agent_api.list_flows", lambda **k: {"flows": []})
    assert "Install browser" in ui.get("/flows").text


# ── POST /browser/install ────────────────────────────────────────────────────

def test_a_signed_in_post_redirects_and_runs_the_command_once(ui, monkeypatch, slow):
    monkeypatch.setattr(PREFLIGHT, _missing)
    r = _post(ui)
    assert r.status_code == 303
    assert r.headers["location"] == "/flows"
    assert _wait(lambda: slow.count() == 1)
    time.sleep(0.2)
    assert slow.count() == 1


def test_a_post_without_the_cookie_is_403_and_starts_nothing(bare, slow):
    assert _post(bare).status_code == 403
    time.sleep(0.2)
    assert slow.count() == 0


def test_a_post_with_a_foreign_origin_is_403_and_starts_nothing(ui, slow):
    assert _post(ui, Origin="http://evil.example").status_code == 403
    time.sleep(0.2)
    assert slow.count() == 0


def test_a_post_while_running_is_409_and_starts_nothing(ui, slow):
    assert _post(ui).status_code == 303
    assert _wait(lambda: slow.count() == 1)
    r = _post(ui)
    assert r.status_code == 409
    assert "already running" in r.text
    time.sleep(0.2)
    assert slow.count() == 1


def test_while_running_the_page_holds_the_refresh_and_the_tail(ui, monkeypatch, slow):
    monkeypatch.setattr(PREFLIGHT, _missing)
    _post(ui)
    assert _wait(lambda: "first line" in ui.get("/flows").text)
    html = ui.get("/flows").text
    assert 'http-equiv="refresh"' in html
    assert "Installing the browser" in html
    assert "/browser/install" not in html          # no second button while one runs
    slow.release()
    assert _wait(lambda: 'http-equiv="refresh"' not in ui.get("/flows").text)


def test_after_success_the_page_says_installed(ui, monkeypatch):
    monkeypatch.setattr(INSTALL_COMMAND, lambda: [sys.executable, "-c", "print('done line')"])
    monkeypatch.setattr(PREFLIGHT, _present)
    _post(ui)
    assert _wait(lambda: "Browser installed" in ui.get("/flows").text)
    html = ui.get("/flows").text
    assert "done line" in html
    assert "separate from the one you use every day" in html
    assert '<details class="log-details" id="install-log"><summary>' in html      # closed


def test_dismiss_removes_the_installed_message(ui, monkeypatch):
    monkeypatch.setattr(INSTALL_COMMAND, lambda: [sys.executable, "-c", "print('done')"])
    monkeypatch.setattr(PREFLIGHT, _present)
    _post(ui)
    assert _wait(lambda: 'action="/browser/dismiss"' in ui.get("/flows").text)
    r = ui.post("/browser/dismiss", data={}, headers={"Origin": ORIGIN})
    assert (r.status_code, r.headers["location"]) == (303, "/flows")
    assert "Browser installed" not in ui.get("/flows").text


def test_dismiss_leaves_a_running_install_alone(ui, monkeypatch, slow):
    monkeypatch.setattr(PREFLIGHT, _missing)
    _post(ui)
    assert _wait(lambda: slow.count() == 1)
    ui.post("/browser/dismiss", data={}, headers={"Origin": ORIGIN})
    html = ui.get("/flows").text
    assert "Installing the browser" in html
    assert "/browser/dismiss" not in html


def test_dismiss_without_the_cookie_or_from_a_foreign_origin_is_403(bare, ui):
    assert bare.post("/browser/dismiss", data={}, headers={"Origin": ORIGIN}).status_code == 403
    assert ui.post("/browser/dismiss", data={}, headers={"Origin": "http://evil.example"}).status_code == 403


def test_a_missing_browser_cannot_be_dismissed(ui, monkeypatch):
    monkeypatch.setattr(PREFLIGHT, _missing)
    assert "/browser/dismiss" not in ui.get("/flows").text


def test_after_a_nonzero_exit_the_page_says_failed_and_shows_the_tail(ui, monkeypatch):
    monkeypatch.setattr(INSTALL_COMMAND, lambda: [
        sys.executable, "-c", "import sys; print('boom detail'); sys.exit(4)"])
    monkeypatch.setattr(PREFLIGHT, _missing)
    _post(ui)
    assert _wait(lambda: "Browser install failed" in ui.get("/flows").text)
    html = ui.get("/flows").text
    assert "boom detail" in html
    assert "exit code 4" in html
    assert 'id="install-log" open>' in html         # the reason is in the log: show it
    assert 'http-equiv="refresh"' not in html
    assert 'action="/browser/install"' in html     # it can be tried again


def test_the_app_keeps_one_install_and_a_test_can_pass_its_own(home, secret):
    mine = BrowserInstall()
    app = create_app(port=PORT, token=secret, browser_install=mine)
    assert app.state.browser_install is mine
    assert isinstance(create_app(port=PORT, token=secret).state.browser_install, BrowserInstall)


def test_shutting_the_app_down_stops_a_running_install(home, secret, slow):
    mine = BrowserInstall()
    with TestClient(create_app(port=PORT, token=secret, browser_install=mine),
                    base_url=ORIGIN, follow_redirects=False) as c:
        c.cookies.set("stepper_ui", secret)
        assert _post(c).status_code == 303
        assert _wait(lambda: mine.status()["state"] == "running" and mine.status()["tail"])
    assert _wait(lambda: mine.status()["state"] == "failed")


def test_after_success_a_reason_that_remains_still_shows_the_button(ui, monkeypatch):
    """An install that exited 0 but left the check unhappy must not hide the reason."""
    monkeypatch.setattr(INSTALL_COMMAND, lambda: [sys.executable, "-c", "print('done')"])
    monkeypatch.setattr(PREFLIGHT, _present)
    _post(ui)
    assert _wait(lambda: "Browser installed" in ui.get("/flows").text)
    monkeypatch.setattr(PREFLIGHT, _missing)
    page = ui.get("/flows").text
    assert "Browser installed" not in page
    assert "chromium is not installed (test)" in page
    assert 'action="/browser/install"' in page


def test_no_install_button_when_playwright_itself_is_missing(ui, monkeypatch):
    import importlib.util
    real = importlib.util.find_spec
    monkeypatch.setattr(PREFLIGHT, lambda *a, **k: ["playwright is not installed (test)"])
    monkeypatch.setattr(importlib.util, "find_spec",
                        lambda name, *a, **k: None if name == "playwright" else real(name, *a, **k))
    page = ui.get("/flows").text
    assert "playwright is not installed (test)" in page
    assert 'action="/browser/install"' not in page
