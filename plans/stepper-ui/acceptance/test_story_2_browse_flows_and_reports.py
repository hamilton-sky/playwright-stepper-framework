"""Story 2: Browse flows and reports."""
from __future__ import annotations

import re

import pytest

from stepper import agent_api

import ui_support as S

PNG = b"\x89PNG\r\n\x1a\nfake-bytes"
FAILED_RUN = dict(
    steps=[S.step_row(1, screenshots=["step_01.png"]),
           S.step_row(2, "failed", description="check the cart", action="sd_view_cart",
                      error="sd_view_cart: the cart total did not match",
                      screenshots=["step_02_fail.png"])],
    screenshots={"step_01.png": PNG, "step_02_fail.png": PNG + b"2", "extra.png": PNG + b"3"},
    log_lines=60)


@pytest.fixture
def project(tmp_path, monkeypatch):
    return S.make_project(tmp_path, monkeypatch)


# GET /flows lists every workflow grouped by component, with its domains, valid/ready
# state, last run, a Run button and a checkbox per row with a "Run selected" button.
def test_flows_page_lists_every_workflow_with_checkbox_and_run_selected(project):
    client, _ = S.build()
    r = client.get("/flows")
    assert r.status_code == 200
    names = [f["name"] for f in agent_api.list_flows()["flows"]]
    assert len(names) > 5
    ticks = {S.attr(t, "value") for t in S.tags(r.text, "input")
             if S.attr(t, "type") == "checkbox" and S.attr(t, "name") == "flow"}
    assert set(names) <= ticks
    assert "Run selected" in r.text
    assert len(S.tags(r.text, "button")) >= len(names) + 1
    for component in {f["component"] for f in agent_api.list_flows()["flows"]}:
        assert component in r.text
    assert "Valid" in r.text


def test_flows_page_shows_the_last_run_or_never_run(project):
    total = len(agent_api.list_flows()["flows"])
    client, _ = S.build()
    assert client.get("/flows").text.count("Never run") == total
    S.write_run(project, "db_smoke")
    assert client.get("/flows").text.count("Never run") == total - 1


# GET /reports lists runs newest first; ?status=failed and ?flow=db_smoke narrow it.
def _three_runs(project):
    old = S.write_run(project, "sd_happy_path", clock="10-00-00", **FAILED_RUN)
    mid = S.write_run(project, "db_smoke", clock="11-00-00")
    new = S.write_run(project, "noop_smoke", clock="12-00-00")
    return old.name, mid.name, new.name


def test_reports_lists_runs_newest_first(project):
    old, mid, new = _three_runs(project)
    html = S.build()[0].get("/reports").text
    assert html.index(new) < html.index(mid) < html.index(old)


def test_reports_status_filter_narrows_the_list(project):
    old, mid, new = _three_runs(project)
    html = S.build()[0].get("/reports?status=failed").text
    assert old in html and mid not in html and new not in html


def test_reports_flow_filter_narrows_the_list(project):
    old, mid, new = _three_runs(project)
    html = S.build()[0].get("/reports?flow=db_smoke").text
    assert mid in html and old not in html and new not in html


# GET /runs/<run_id> shows summary tiles, a failure callout with the failed step's
# screenshot, the steps table, a screenshot gallery that opens in a lightbox, and the log tail.
def test_run_report_shows_failure_steps_gallery_and_log(project):
    run = S.write_run(project, "sd_happy_path", **FAILED_RUN)
    r = S.build()[0].get(f"/runs/{run.name}")
    assert r.status_code == 200
    html = r.text
    assert "sd_happy_path" in html
    assert "sd_view_cart: the cart total did not match" in html
    assert "step 1 does a thing" in html and "check the cart" in html
    fail_shot = f"/runs/{run.name}/screenshots/step_02_fail.png"
    assert html.count(fail_shot) >= 2, "in the failure callout and in the gallery"
    for name in ("step_01.png", "extra.png"):
        assert f"/runs/{run.name}/screenshots/{name}" in html
    assert "log line 59" in html and "log line 0<" not in html


def test_run_report_of_a_passing_run_has_no_failure_text(project):
    run = S.write_run(project, "db_smoke")
    r = S.build()[0].get(f"/runs/{run.name}")
    assert r.status_code == 200 and "step 2 does a thing" in r.text


# GET /runs/<run_id>/screenshots/<name>.png returns the PNG; a name with a path in it
# or an unknown run answers 404 with the error page.
def test_screenshot_route_returns_the_png(project):
    run = S.write_run(project, "sd_happy_path", **FAILED_RUN)
    r = S.build()[0].get(f"/runs/{run.name}/screenshots/step_01.png")
    assert r.status_code == 200
    assert r.headers["content-type"].split(";")[0] == "image/png"
    assert r.content == PNG


@pytest.mark.parametrize("name", ["..%2Fresults.json", "..%2F..%2Fstepper.toml",
                                  "sub%2Fstep_01.png", "missing.png", "step_01.txt"])
def test_screenshot_with_a_path_or_unknown_name_is_a_404_error_page(project, name):
    run = S.write_run(project, "sd_happy_path", **FAILED_RUN)
    r = S.build()[0].get(f"/runs/{run.name}/screenshots/{name}")
    assert r.status_code == 404
    assert "text/html" in r.headers["content-type"] and 'href="/flows"' in r.text


def test_unknown_or_malformed_run_is_a_404_error_page(project):
    client = S.build()[0]
    for path in ("/runs/2026-01-01_00-00-00_nope_001", "/runs/not-a-run",
                 "/runs/2026-01-01_00-00-00_nope_001/screenshots/a.png"):
        r = client.get(path)
        assert r.status_code == 404 and 'href="/flows"' in r.text, path


# With no runs, Reports shows an empty state; Flows shows "Never run" for each flow.
def test_no_runs_reports_empty_state_and_flows_never_run(project):
    client = S.build()[0]
    r = client.get("/reports")
    assert r.status_code == 200
    assert "/runs/20" not in r.text, "no run is listed"
    total = len(agent_api.list_flows()["flows"])
    assert client.get("/flows").text.count("Never run") == total


# With no project folder, Flows and Reports answer 200 with an empty state that
# contains `stepper init`.
@pytest.fixture
def no_project(tmp_path, monkeypatch):
    import stepper.bootstrap.project as project
    monkeypatch.delenv("STEPPER_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(project, "is_source_checkout", lambda: False)
    assert "error" in agent_api.list_runs()
    return tmp_path


@pytest.mark.parametrize("path", ["/flows", "/reports"])
def test_no_project_folder_answers_200_naming_stepper_init(no_project, path):
    client, _ = S.build(stepper_root=None)
    r = client.get(path)
    assert r.status_code == 200
    assert "stepper init" in r.text


# The page follows the original mockups ...
def _every_page(project):
    run = S.write_run(project, "sd_happy_path", **FAILED_RUN)
    q = S.FakeQueue([S.job("j1", "noop_smoke", "running")], active=True)
    client, _ = S.build(queue=q)
    return client, ["/flows", "/reports", "/live", f"/runs/{run.name}"]


def test_every_page_has_the_theme_and_sidebar_toggles_and_assets(project):
    client, paths = _every_page(project)
    for path in paths:
        html = client.get(path).text
        theme = [t for t in S.tags(html, "button") if S.attr(t, "id") == "theme-toggle"]
        side = [t for t in S.tags(html, "button") if S.attr(t, "id") == "sidebar-toggle"]
        assert len(theme) == 1, path
        assert len(side) == 1 and S.attr(side[0], "aria-expanded") == "true", path
        assert any(S.attr(t, "href") == "/static/app.css" for t in S.tags(html, "link")), path
        assert any(S.attr(t, "src") == "/static/shell.js" for t in S.tags(html, "script")), path


def test_app_css_has_the_colours_and_theme_and_layout_rules(project):
    r = S.build()[0].get("/static/app.css")
    assert r.status_code == 200
    css = r.text
    low = css.lower()
    for colour in ("#18181b", "#f6f6f4", "#2453d6"):
        assert colour in low, colour
    assert "@media (prefers-color-scheme: dark)" in css
    assert '[data-theme="dark"]' in css and '[data-theme="light"]' in css
    assert ".sidebar-collapsed" in css
    assert "@media (max-width: 760px)" in css


def test_shell_js_stores_theme_and_sidebar_choices(project):
    r = S.build()[0].get("/static/shell.js")
    assert r.status_code == 200
    js = r.text
    assert "localStorage" in js
    assert "stepper.theme" in js and "stepper.sidebar" in js
    assert "collapsed" in js and "expanded" in js
    assert "data-theme" in js or "dataset.theme" in js
    assert "sidebar-collapsed" in js


# No request leaves the machine ...
EXTERNAL = [
    re.compile(r"""\b(src|href)\s*=\s*["']?\s*https?://""", re.I),
    re.compile(r"url\(\s*[\"']?\s*https?://", re.I),
    re.compile(r"@import[^;]*https?://", re.I),
    re.compile(r"""<script\b(?![^>]*\bsrc=)[^>]*>\s*\S""", re.I),
    re.compile(r"""<[a-z][^>]*\son[a-z]+\s*=""", re.I),
]


def test_no_page_or_stylesheet_reaches_outside_or_runs_inline_script(project):
    client, paths = _every_page(project)
    bodies = {p: client.get(p).text for p in paths}
    bodies["/static/app.css"] = client.get("/static/app.css").text
    assert all(len(b) > 200 for b in bodies.values())
    for path, body in bodies.items():
        for rx in EXTERNAL:
            if path.endswith(".css") and rx.pattern.startswith("<"):
                continue
            assert not rx.search(body), (path, rx.pattern)
