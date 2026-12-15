"""The page shell, the Flows page and the Reports page."""
import json
import re
import secrets

import pytest

from starlette.testclient import TestClient

import stepper.bootstrap.project as project
from stepper.ui.app import create_app

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
RUN_ID = "2026-12-14_15-28-03_db_smoke_001"
PAGES = ["/", "/flows", "/reports", "/static/app.css"]


def _db_smoke_run(home, run_id=RUN_ID):
    run = home / "reports" / run_id
    (run / "screenshots").mkdir(parents=True)
    (run / "logs").mkdir()
    steps = [
        {"num": 1, "action": "db_execute", "description": "make table", "status": "passed",
         "duration_ms": 10, "screenshots": ["step_01.png"], "error": ""},
        {"num": 2, "action": "db_query", "description": "read rows", "status": "passed",
         "duration_ms": 20, "screenshots": [], "error": ""},
    ]
    (run / "results.json").write_text(json.dumps({"test_id": run_id, "steps": steps}))
    (run / "summary.json").write_text(json.dumps({
        "suite": "db_smoke", "started_at": "2026-12-14T15:28:03", "total_steps": 2,
        "passed": 2, "failed": 0, "skipped": 0, "total_duration_ms": 30}))
    (run / "screenshots" / "step_01.png").write_bytes(b"\x89PNG fake")
    (run / "logs" / "run.log").write_text("line 1\nline 2\n")


@pytest.fixture
def secret():
    return secrets.token_urlsafe(32)


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder = (tmp_path / "proj").resolve()
    project.init_project(folder)
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    return folder


def _client(secret, with_cookie=True):
    c = TestClient(create_app(port=PORT, token=secret), base_url=ORIGIN, follow_redirects=False)
    if with_cookie:
        c.cookies.set("stepper_ui", secret)
    return c


@pytest.fixture
def client(home, secret):
    _db_smoke_run(home)
    return _client(secret)


@pytest.fixture
def empty_client(home, secret):
    return _client(secret)


@pytest.fixture
def no_project_client(tmp_path, monkeypatch, secret):
    monkeypatch.delenv("STEPPER_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(project, "is_source_checkout", lambda: False)
    return _client(secret)


def test_flows_and_reports_name_db_smoke_and_the_run(client):
    flows = client.get("/flows")
    assert flows.status_code == 200
    assert "db_smoke" in flows.text
    reports = client.get("/reports")
    assert reports.status_code == 200
    assert "db_smoke" in reports.text
    assert f"/runs/{RUN_ID}" in reports.text


def test_root_redirects_to_flows(client):
    r = client.get("/")
    assert r.status_code == 303
    assert r.headers["location"] == "/flows"


def test_reports_filters_narrow_the_list(client):
    r = client.get("/reports?status=passed&flow=noop_smoke")
    assert r.status_code == 200
    assert RUN_ID not in r.text
    assert RUN_ID in client.get("/reports?status=passed&flow=db_smoke").text
    assert RUN_ID not in client.get("/reports?status=failed").text


def test_flows_has_a_run_form_and_checkboxes(client):
    text = client.get("/flows").text
    assert 'action="/runs"' in text
    assert 'name="flow"' in text
    assert "Run selected" in text
    assert "/reports?flow=db_smoke" in text


@pytest.mark.parametrize("path", PAGES)
def test_no_cookie_is_403(home, secret, path):
    assert _client(secret, with_cookie=False).get(path).status_code == 403


@pytest.mark.parametrize("path", PAGES)
def test_foreign_host_is_400(client, path):
    assert client.get(path, headers={"Host": f"evil.example:{PORT}"}).status_code == 400


def test_reports_with_no_runs_shows_the_empty_state(empty_client):
    r = empty_client.get("/reports")
    assert r.status_code == 200
    assert "No runs yet" in r.text
    assert "/flows" in r.text


def test_no_project_folder_says_stepper_init(no_project_client):
    for path in ("/flows", "/reports"):
        r = no_project_client.get(path)
        assert r.status_code == 200
        assert "stepper init" in r.text


def test_shell_has_the_toggles_and_the_assets(client):
    text = client.get("/flows").text
    assert 'id="theme-toggle"' in text
    assert 'id="sidebar-toggle"' in text
    assert 'aria-expanded="true"' in text
    assert "/static/app.css" in text
    assert "/static/shell.js" in text
    assert 'aria-current="page"' in text
    assert "127.0.0.1:8765" in text
    assert 'action="/quit"' in text
    assert text.index("skip-link") < text.index('id="theme-toggle"')


def test_stylesheet_holds_the_tokens_and_blocks(client):
    css = client.get("/static/app.css")
    assert css.status_code == 200
    low = css.text.lower()
    for colour in ("#18181b", "#f6f6f4", "#2453d6"):
        assert colour in low
    for needle in ("prefers-color-scheme: dark", '[data-theme="dark"]', '[data-theme="light"]',
                   ".sidebar-collapsed", "max-width: 760px", "prefers-reduced-motion"):
        assert needle in css.text


def test_script_holds_the_storage_keys(client):
    js = client.get("/static/shell.js")
    assert js.status_code == 200
    for needle in ("stepper.theme", "stepper.sidebar", "data-theme", "sidebar-collapsed"):
        assert needle in js.text


def test_nothing_loads_from_another_origin_and_nothing_is_inline(client, no_project_client):
    bodies = [client.get(p).text for p in ("/flows", "/reports", "/no/such")]
    bodies.append(client.get("/static/app.css").text)
    bodies.append(no_project_client.get("/flows").text)
    external = re.compile(r"""(?:src=|href=|url\(|@import)\s*["']?\s*https?://""", re.I)
    for body in bodies:
        assert not external.search(body)
    for body in bodies[:3] + bodies[4:]:
        for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", body, re.S | re.I):
            assert m.group(2).strip() == ""
        assert not re.search(r"<[a-z][^>]*\son[a-z]+\s*=", body, re.I)
