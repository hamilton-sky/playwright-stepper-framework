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
PAGES = ["/", "/flows", "/reports", "/static/app.css", f"/runs/{RUN_ID}",
         f"/runs/{RUN_ID}/screenshots/step_01.png"]
FAILED_ID = "2026-12-14_16-00-00_sd_happy_path_001"
PARTIAL_ID = "2026-12-14_17-00-00_db_smoke_001"
PNG = b"\x89PNG\r\n\x1a\nreal-bytes"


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


@pytest.fixture(autouse=True)
def browser_present(monkeypatch):
    """The Flows page asks whether a browser is installed; these tests do not depend on the host."""
    monkeypatch.setattr("stepper.domains.web.launch.browser_preflight", lambda *a, **k: [])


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
    # the banner follows the flow filter, not the status one, so it may still name the run
    assert f'value="{RUN_ID}"' not in client.get("/reports?status=failed").text


def test_flows_has_a_run_form_and_checkboxes(client):
    text = client.get("/flows").text
    assert 'action="/runs"' in text
    assert 'name="flow"' in text
    assert "Run selected" in text
    assert "/flows/db_smoke" in text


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
    for colour in ("#0c203f", "#f3f8ff", "#1559ed"):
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
    bodies.append(client.get(f"/runs/{RUN_ID}").text)
    external = re.compile(r"""(?:src=|href=|url\(|@import)\s*["']?\s*https?://""", re.I)
    for body in bodies:
        assert not external.search(body)
    for body in bodies[:3] + bodies[4:]:
        for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", body, re.S | re.I):
            assert m.group(2).strip() == ""
        assert not re.search(r"<[a-z][^>]*\son[a-z]+\s*=", body, re.I)


def _failed_run(home):
    run = home / "reports" / FAILED_ID
    (run / "screenshots").mkdir(parents=True)
    (run / "logs").mkdir()
    steps = [
        {"num": 1, "action": "sd_login", "description": "log in", "status": "passed",
         "duration_ms": 1200, "screenshots": [], "error": ""},
        {"num": 2, "action": "sd_checkout", "description": "check out", "status": "failed",
         "duration_ms": 900, "screenshots": ["fail_02.png"],
         "error": "sd_checkout: fill_postal_code() did not act <b>"},
        {"num": 3, "action": "sd_view_cart", "description": "look at the cart",
         "status": "skipped", "duration_ms": 0, "screenshots": [], "error": "",
         "skip_reason": "when was false"},
    ]
    (run / "results.json").write_text(json.dumps({"test_id": FAILED_ID, "steps": steps}))
    (run / "summary.json").write_text(json.dumps({
        "suite": "sd_happy_path", "started_at": "2026-12-14T16:00:00", "total_steps": 3,
        "passed": 1, "failed": 1, "skipped": 1, "total_duration_ms": 2100}))
    (run / "screenshots" / "fail_02.png").write_bytes(PNG)
    (run / "logs" / "run.log").write_text("boot\nboom\n")


def _partial_run(home):
    run = home / "reports" / PARTIAL_ID
    run.mkdir(parents=True)
    rows = [{"num": 1, "action": "db_execute", "description": "make table",
             "status": "passed", "duration_ms": 5, "screenshots": [], "error": ""}]
    (run / "progress.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_run_report_names_every_step_and_its_header(client):
    r = client.get(f"/runs/{RUN_ID}")
    assert r.status_code == 200
    for text in ("make table", "read rows", "db_smoke", "Passed", RUN_ID, "Reports",
                 'action="/runs"', 'value="db_smoke"', "Run again", "<caption",
                 "line 1", "line 2", 'role="meter"', "100%"):
        assert text in r.text, text
    assert "/static/lightbox.js" in r.text
    assert "Failure" not in r.text


def test_screenshot_route_serves_the_png_bytes(client):
    r = client.get(f"/runs/{RUN_ID}/screenshots/step_01.png")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content == b"\x89PNG fake"
    assert f"/runs/{RUN_ID}/screenshots/step_01.png" in client.get(f"/runs/{RUN_ID}").text


def test_failed_run_shows_the_callout_with_error_and_screenshot(home, secret):
    _failed_run(home)
    c = _client(secret)
    r = c.get(f"/runs/{FAILED_ID}")
    assert r.status_code == 200
    assert "fill_postal_code() did not act &lt;b&gt;" in r.text
    assert "<b>" not in r.text
    assert 'aria-label="Failure"' in r.text
    shot = f"/runs/{FAILED_ID}/screenshots/fail_02.png"
    assert r.text.count(shot) >= 2
    assert "when was false" in r.text
    assert "look at the cart" in r.text
    assert "50%" in r.text
    assert c.get(shot).content == PNG


def test_incomplete_run_shows_its_steps_and_says_it_did_not_finish(home, secret):
    _partial_run(home)
    r = _client(secret).get(f"/runs/{PARTIAL_ID}")
    assert r.status_code == 200
    assert "make table" in r.text
    assert "did not finish" in r.text
    assert "there is no summary" in r.text


def test_incomplete_run_with_a_summary_says_what_went_wrong(home, secret):
    _db_smoke_run(home)
    run = home / "reports" / RUN_ID
    summary = json.loads((run / "summary.json").read_text())
    (run / "summary.json").write_text(json.dumps({**summary, "needs_finished": True}))
    (run / "finished.json").write_text(json.dumps(
        {"finished_at": "2026-12-14T15:28:04", "problem": "RuntimeError: <b>would not close"}))
    text = _client(secret).get(f"/runs/{RUN_ID}").text
    assert "RuntimeError: &lt;b&gt;would not close" in text
    assert "there is no summary" not in text


@pytest.mark.parametrize("path", [
    "/runs/2026-01-01_00-00-00_nope_001",
    "/runs/not-a-run",
    f"/runs/{RUN_ID}/screenshots/..%2Fsummary.json",
    f"/runs/{RUN_ID}/screenshots/missing.png",
    "/runs/2026-01-01_00-00-00_nope_001/screenshots/a.png",
])
def test_unknown_run_or_screenshot_is_the_404_page(client, path):
    r = client.get(path)
    assert r.status_code == 404
    assert "text/html" in r.headers["content-type"]
    assert "Back to Flows" in r.text


def test_screenshot_refuses_a_name_with_a_path_in_it(home):
    from stepper import agent_api

    _db_smoke_run(home)
    assert "error" in agent_api.screenshot(RUN_ID, "../summary.json", stepper_root=home)


def test_lightbox_script_handles_the_keys_and_focus(client):
    js = client.get("/static/lightbox.js")
    assert js.status_code == 200
    for needle in ("Escape", "ArrowLeft", "ArrowRight", "focus", "data-lightbox"):
        assert needle in js.text


def test_sidebar_focus_ring_is_light_enough_on_the_dark_sidebar(client):
    css = client.get("/static/app.css").text
    assert re.search(r"--sidebar-focus:\s*#8aa6f7", css, re.I)
    assert re.search(r"\.sidebar\s+:focus-visible\s*\{[^}]*outline-color:\s*var\(--sidebar-focus\)", css, re.I)


def test_filters_keep_focus_across_the_reload(client):
    js = client.get("/static/shell.js").text
    assert "sessionStorage" in js
    assert "stepper.focus" in js
    assert ".focus()" in js


def test_toggles_keep_a_constant_accessible_name(client):
    text = client.get("/flows").text
    assert re.search(r'id="theme-toggle"[^>]*aria-label="Dark theme"[^>]*aria-pressed', text)
    assert re.search(r'id="sidebar-toggle"[^>]*aria-label="Stepper sidebar"[^>]*aria-expanded', text)
    js = client.get("/static/shell.js").text
    assert "Expand sidebar" not in js and "Collapse sidebar" not in js


def test_collapsed_rail_nav_links_keep_a_name_and_a_label(client):
    text = client.get("/flows").text
    for name in ("Flows", "Reports", "Schedules", "Live"):
        assert re.search(
            rf'<a href="/[a-z]+" aria-label="{name}"[^>]*>.*?<span class="label">{name}</span>',
            text)
    assert '<main class="main" id="main" tabindex="-1">' in text


def test_a_run_with_an_aware_time_or_a_text_duration_does_not_break_the_pages(home, secret):
    _db_smoke_run(home)
    path = home / "reports" / RUN_ID / "summary.json"
    data = json.loads(path.read_text())
    data.update(started_at="2026-12-14T15:28:03Z", total_duration_ms="soon")
    path.write_text(json.dumps(data))
    c = _client(secret)
    assert c.get("/flows").status_code == 200
    assert c.get("/reports").status_code == 200


def _flows_answer():
    base = {"component": "demo", "domains": ["web"], "last_run": None}
    return {"flows": [
        {**base, "name": "ok_flow", "valid": True, "ready": True},
        {**base, "name": "bad_flow", "valid": False, "issues": 2},
        {**base, "name": "broken_flow", "valid": False, "error": "unreadable: boom"},
        {**base, "name": "later_flow", "valid": True, "ready": False, "missing": ["web"]},
    ], "not_ready_here": {"web": ["no browser installed"]}}


def test_flow_rows_say_why_a_run_is_unavailable(client, monkeypatch):
    from stepper import agent_api

    monkeypatch.setattr(agent_api, "list_flows", lambda **kw: _flows_answer())
    text = client.get("/flows").text
    assert "2 issues" in text
    assert "Not ready · web" in text
    assert "Valid" in text
    assert text.count('aria-disabled="true"') == 3
    assert 'aria-label="Run bad_flow, unavailable"' in text
    assert 'aria-label="Run ok_flow"' in text
    assert "unreadable: boom" in text
    assert "no browser installed" in text
    assert len(re.findall(r'aria-describedby="(why-[^"]+)"', text)) == 3
    assert len(set(re.findall(r'id="(why-[^"]+)"', text))) == 3
    assert text.count(" disabled>") == 3
    assert 'aria-label="Select ok_flow">' in text


def test_the_logo_is_the_sidebar_toggle_with_a_tooltip(client):
    text = client.get("/flows").text
    toggles = re.findall(r'<button[^>]*id="sidebar-toggle"[^>]*>.*?</button>', text, re.S)
    assert len(toggles) == 1
    logo = toggles[0]
    assert 'class="brand"' in logo and "/static/icon.svg" in logo
    assert 'title="Collapse sidebar"' in logo
    assert 'data-tip-open="Collapse sidebar"' in logo and 'data-tip-closed="Expand sidebar"' in logo
    # The old Collapse button at the bottom is gone, and the logo no longer links to Flows.
    assert '<a class="brand"' not in text and "i-collapse" not in text
    js = client.get("/static/shell.js").text
    assert "data-tip-closed" in js and '"title"' in js


def test_reports_shows_cards_by_default_and_a_list_on_request(client, monkeypatch):
    # The banner counts the last 7 days, so pin "today" to the fixture runs'
    # week: against the real clock this test started failing on 2026-12-21.
    import datetime as _dt

    class _FixtureWeek(_dt.date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 15)

    monkeypatch.setattr("stepper.ui.app.date", _FixtureWeek)
    cards = client.get("/reports").text
    assert 'class="run-card"' in cards and 'class="banner"' in cards
    assert 'aria-current="page"' in cards and "Showing 1" in cards
    listed = client.get("/reports?view=list").text
    assert 'class="run-card"' not in listed and 'class="runs"' in listed


def test_reports_pages_past_the_first(client):
    r = client.get("/reports?page=99")
    assert r.status_code == 200 and "run-card" in r.text
    assert client.get("/reports?page=nope").status_code == 200


# ── the Flows page: banner, cards, list ──────────────────────────────────────

def _flows_with_runs():
    def run(status, n):
        return {"run_id": f"r{n}", "status": status, "started_at": f"2026-12-14T1{n}:00:00"}
    base = {"component": "demo", "domains": ["web"]}
    return {"flows": [
        {**base, "name": "ok_flow", "valid": True, "ready": True, "own": True, "title": "Happy path",
         "last_run": run("passed", 1)},
        {**base, "name": "red_flow", "valid": True, "ready": True, "last_run": run("failed", 2)},
        {**base, "name": "new_flow", "valid": True, "ready": True, "last_run": None},
        {**base, "name": "bad_flow", "valid": False, "issues": 2, "last_run": None},
        {**base, "component": "other", "name": "later_flow", "valid": True, "ready": False,
         "missing": ["web"], "last_run": None},
    ], "not_ready_here": {"web": ["no browser installed"]}}


@pytest.fixture
def flows_client(client, monkeypatch):
    from stepper import agent_api

    monkeypatch.setattr(agent_api, "list_flows", lambda **kw: _flows_with_runs())
    return client


def test_flows_banner_counts_what_the_flows_say(flows_client):
    text = flows_client.get("/flows").text
    banner = re.search(r'<section class="banner".*?</section>', text, re.S).group(0)
    assert re.search(r'tile-label">Flows</div><div class="tile-num">5<', banner)
    assert "3 ready to run" in banner and "1 not ready" in banner and "1 invalid" in banner
    assert re.search(r'Passed last run.*?tile-num[^>]*>1<span class="tile-of"> of 2', banner, re.S)
    assert "3 never run" in banner
    assert re.search(r'href="/reports\?status=failed".*?Failed last run.*?>1<', banner, re.S)
    assert 'href="/flows/red_flow"' in banner and "last run failed" in banner
    assert 'href="/flows/bad_flow"' in banner and 'href="/flows/later_flow"' in banner
    assert 'href="/runs/r2"' in banner                       # the newest last run


def test_flows_defaults_to_cards_with_group_headings_and_a_view_switch(flows_client):
    text = flows_client.get("/flows").text
    assert text.count('class="run-card flow-card"') == 5
    assert "<table" not in text
    assert re.search(r'<h2 class="day-head"[^>]*>demo <span class="n">4 flows', text)
    assert re.search(r'<h2 class="day-head"[^>]*>other <span class="n">1 flow<', text)
    switch = re.search(r'<nav class="view-switch".*?</nav>', text, re.S).group(0)
    assert re.search(r'<a href="/flows" aria-current="page">.*?Cards', switch, re.S)
    assert 'href="/flows?view=list"' in switch and switch.count("aria-current") == 1
    assert "Run selected" in text and "Run selected with settings" in text


def test_a_flow_card_has_run_settings_and_delete_and_the_checkbox(flows_client):
    text = flows_client.get("/flows").text
    card = re.search(r'<article class="run-card flow-card"[^>]*aria-labelledby="(fc-1-\d)".*?</article>',
                     text[text.index('href="/flows/ok_flow"') - 600:], re.S).group(0)
    assert 'href="/flows/ok_flow"' in card and "Happy path" in card
    assert 'aria-label="Run ok_flow"' in card
    assert 'aria-label="Run ok_flow with settings"' in card and "data-run-settings" in card
    assert 'aria-label="Delete flow ok_flow"' in card
    assert 'name="flow" value="ok_flow" form="run-selected" aria-label="Select ok_flow">' in card
    assert "Passed" in card and 'href="/runs/r1"' in card
    assert "Never run" in text                               # the cards without a run


def test_card_view_keeps_the_disabled_run_and_its_reason(flows_client):
    text = flows_client.get("/flows").text
    assert text.count('aria-disabled="true"') == 2
    assert 'aria-label="Run bad_flow, unavailable"' in text
    assert "no browser installed" in text
    ids = re.findall(r'aria-describedby="(why-[^"]+)"', text)
    assert len(ids) == 2 and all(f'id="{i}"' in text for i in ids)
    assert text.count(" disabled>") == 2
    assert 'aria-label="Delete flow red_flow"' not in text     # only own flows can be deleted


def test_list_view_still_renders_the_table(flows_client):
    text = flows_client.get("/flows?view=list").text
    assert "<table" in text and "flow-card" not in text
    assert 'class="banner"' in text                          # the banner shows in both views
    assert re.search(r'<a href="/flows\?view=list" aria-current="page">', text)
    assert text.count('aria-label="Run ok_flow"') == 1 and 'aria-label="Delete flow ok_flow"' in text
    assert text.count('aria-disabled="true"') == 2
    assert flows_client.get("/flows?view=nonsense").text.count('class="run-card flow-card"') == 5


def test_flows_without_any_flow_has_no_banner(client, monkeypatch):
    from stepper import agent_api

    monkeypatch.setattr(agent_api, "list_flows", lambda **kw: {"flows": [], "not_ready_here": {}})
    text = client.get("/flows").text
    assert 'class="banner"' not in text and client.get("/flows?view=list").status_code == 200
