"""The UI's Schedules page: list, form, add, edit, pause, resume, delete, the gate.

Never a real scheduler: a fake crontab sits first on PATH, HOME and STEPPER_HOME are temp
folders, and the OS is pretended to be Linux.
"""
import json
import re
import secrets
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from stepper.tests.unit.fake_tools import install_fake_tool
from starlette.testclient import TestClient

from stepper import agent_api
from stepper.bootstrap import project
from stepper.ui import app as ui_app
from stepper.ui.app import create_app

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
RUN_A = "2026-12-14_15-28-03_db_smoke_001"

_CRONTAB = """import os, sys
table = os.environ["CRONTAB_FILE"]
if sys.argv[1:2] == ["-l"]:
    if not os.path.exists(table):
        sys.stderr.write("no crontab for tester\\n")
        sys.exit(1)
    sys.stdout.write(open(table).read())
else:
    data = sys.stdin.read()
    open(table + ".tmp", "w").write(data)
    os.replace(table + ".tmp", table)
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    import platform
    home = tmp_path / "home"
    home.mkdir()
    folder, _ = project.init_project(tmp_path / "proj")
    fake = tmp_path / "bin"
    fake.mkdir()
    install_fake_tool(fake, "crontab", _CRONTAB)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    monkeypatch.setenv("PATH", f"{fake}{__import__('os').pathsep}{__import__('os').environ['PATH']}")
    monkeypatch.setenv("CRONTAB_FILE", str(tmp_path / "crontab.table"))
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    return SimpleNamespace(tmp=tmp_path, proj=folder, table=tmp_path / "crontab.table")


@pytest.fixture
def secret():
    return secrets.token_urlsafe(32)


def _client(secret, with_cookie=True):
    c = TestClient(create_app(port=PORT, token=secret), base_url=ORIGIN, follow_redirects=False)
    if with_cookie:
        c.cookies.set("stepper_ui", secret)
    return c


@pytest.fixture
def ui(env, secret):
    return _client(secret)


def post(client, path, data=None, **headers):
    h = {"Origin": ORIGIN}
    h.update(headers)
    return client.post(path, data=data or {}, headers=h)


def cron(env):
    if not env.table.exists():
        return []
    return [x for x in env.table.read_text().splitlines() if "stepper-schedule:" in x]


def add(flows=("db_smoke",), kind="daily", **kw):
    got = agent_api.add_schedule(list(flows), kind, **kw)
    assert got.get("added") is True, got
    return got["schedule"]


def rows():
    return agent_api.list_schedules()["schedules"]


def write_last(env, sid, run_id=RUN_A, status="passed"):
    d = env.proj / "schedules"
    d.mkdir(exist_ok=True)
    (d / f"{sid}.last.json").write_text(json.dumps(
        {"at": "2026-12-15T09:00:04", "status": status,
         "runs": [{"flow": "db_smoke", "run_id": run_id, "status": status}]}))


# ── the sidebar ──────────────────────────────────────────────────────────────

def test_sidebar_link_sits_between_reports_and_live(env, ui):
    text = ui.get("/schedules").text
    nav = re.search(r'<nav class="nav".*?</nav>', text, re.S).group(0)
    assert re.findall(r'<a href="(/[a-z]+)"', nav) == ["/flows", "/reports", "/schedules", "/live",
                                                        "/settings"]
    link = re.search(r'<a href="/schedules".*?</a>', nav, re.S).group(0)
    assert 'aria-label="Schedules"' in link and 'aria-current="page"' in link
    assert '<span class="label">Schedules</span>' in link
    assert 'id="i-schedules"' in text and '<use href="#i-schedules"/>' in link
    assert 'aria-current' not in re.search(r'<a href="/flows".*?</a>', nav, re.S).group(0)


# ── the list ─────────────────────────────────────────────────────────────────

def test_list_shows_the_schedule_its_next_run_and_flows(env, ui):
    s = add(["db_smoke", "noop_smoke"], "daily", at="09:00", label="Morning checks")
    t = ui.get("/schedules").text
    assert "Morning checks" in t and "Daily at 09:00" in t
    assert "db_smoke" in t and "noop_smoke" in t
    assert s["next_run"].replace("T", " ")[:16] in t
    assert re.search(r"in \d+ (min|h|days?)\b", t)
    assert "Not run yet" in t
    assert f'href="/schedules/{s["id"]}/edit"' in t


def test_the_last_result_is_a_badge_linking_to_its_run(env, ui):
    s = add(["db_smoke"], "daily", at="09:00")
    write_last(env, s["id"], RUN_A, "failed")
    t = ui.get("/schedules").text
    assert "Not run yet" not in t
    assert f'href="/runs/{RUN_A}"' in t and "badge--failed" in t and "Failed" in t


def test_a_last_result_with_a_hostile_run_id_is_not_linked(env, ui):
    s = add(["db_smoke"], "daily", at="09:00")
    write_last(env, s["id"], '"><script>alert(1)</script>', "passed")
    t = ui.get("/schedules").text
    assert "<script>alert" not in t and "/runs/%22" not in t


def test_paused_shows_resume_and_no_next_run(env, ui):
    s = add(["db_smoke"], "daily", at="09:00")
    agent_api.pause_schedule(s["id"])
    t = ui.get("/schedules").text
    assert "Paused" in t and not re.search(r"\d{4}-\d{2}-\d{2} 09:00", t)
    assert f'action="/schedules/{s["id"]}/resume"' in t
    assert f'action="/schedules/{s["id"]}/pause"' not in t


def test_every_row_has_edit_pause_and_delete(env, ui):
    s = add(["db_smoke"], "daily", at="09:00")
    t = ui.get("/schedules").text
    assert f'action="/schedules/{s["id"]}/pause"' in t
    assert f'action="/schedules/{s["id"]}/delete"' in t
    assert f'aria-label="Pause schedule {s["id"]}"' in t
    assert f'aria-label="Delete schedule {s["id"]}"' in t


def test_empty_state(env, ui):
    r = ui.get("/schedules")
    assert r.status_code == 200
    assert "No schedules yet" in r.text and "scheduler" in r.text
    assert 'href="/schedules/new"' in r.text


def test_no_project_state(env, ui, monkeypatch):
    monkeypatch.delenv("STEPPER_HOME")
    monkeypatch.chdir(env.tmp)
    monkeypatch.setattr(project, "is_source_checkout", lambda: False)
    r = ui.get("/schedules")
    assert r.status_code == 200 and "stepper init" in r.text
    assert ui.get("/schedules/new").status_code == 200


def test_a_broken_schedules_file_shows_the_error_and_no_list(env, ui):
    (env.proj / "schedules.json").write_text("{not json")
    r = ui.get("/schedules")
    assert r.status_code == 200
    assert "callout--bad" in r.text and "schedules.json" in r.text
    assert "No schedules yet" not in r.text


# ── the until filter ─────────────────────────────────────────────────────────

def test_until_describes_the_future():
    now = datetime(2026, 12, 15, 9, 0, 0)

    def f(**kw):
        return ui_app.until((now + timedelta(**kw)).isoformat(), now)
    assert f(seconds=30) == "in under a minute"
    assert f(minutes=5, seconds=10) == "in 5 min"
    assert f(hours=9, minutes=10) == "in 9 h"
    assert f(days=2, hours=3) == "in 2 days"
    assert f(days=1, hours=1) == "in 1 day"
    assert ui_app.until("nonsense", now) == ""
    assert ui_app.until(None, now) == ""
    assert ui_app.until((now - timedelta(minutes=3)).isoformat(), now) == ""


# ── the form ─────────────────────────────────────────────────────────────────

def test_the_new_form_has_every_field_with_a_visible_label(env, ui):
    t = ui.get("/schedules/new").text
    assert 'action="/schedules"' in t
    for name in ("label", "at", "every_hours"):
        assert re.search(rf'name="{name}"', t)
    assert re.search(r'<input[^>]*type="time"[^>]*name="at"|<input[^>]*name="at"[^>]*type="time"', t)
    kinds = re.findall(r'<input[^>]*name="kind"[^>]*>', t)
    assert {re.search(r'value="([^"]+)"', k).group(1) for k in kinds} == {"daily", "weekly", "every"}
    names = {re.search(r'value="([^"]+)"', m).group(1)
             for m in re.findall(r'<input[^>]*name="flow"[^>]*>', t)}
    assert names == {f["name"] for f in agent_api.list_flows(check_ready=False)["flows"]}
    days = re.findall(r'<input[^>]*name="day"[^>]*>', t)
    assert len(days) == 7
    for n in (1, 2, 3, 4, 6, 8, 12):
        assert re.search(rf'<option[^>]*value="{n}"', t)
    assert not re.search(r'<option[^>]*value="(5|7|24)"', t)
    assert '<label for="f-label">' in t and '<label for="f-at">' in t


def test_a_valid_post_adds_the_schedule_and_the_cron_line(env, ui):
    r = post(ui, "/schedules", {"label": "Morning checks", "flow": ["db_smoke", "noop_smoke"],
                                "kind": "daily", "at": "09:00"})
    assert r.status_code == 303 and r.headers["location"] == "/schedules"
    (s,) = rows()
    assert s["flows"] == ["db_smoke", "noop_smoke"] and s["label"] == "Morning checks"
    (line,) = cron(env)
    assert line.startswith("0 9 * * * ") and f"schedule fire {s['id']}" in line
    assert "Morning checks" in ui.get("/schedules").text


def test_weekly_and_every_forms_are_saved(env, ui):
    assert post(ui, "/schedules", {"flow": ["db_smoke"], "kind": "weekly", "at": "07:30",
                                   "day": ["mon", "wed"]}).status_code == 303
    assert post(ui, "/schedules", {"flow": ["db_smoke"], "kind": "every", "at": "00:15",
                                   "every_hours": "6"}).status_code == 303
    got = {s["kind"]: s for s in rows()}
    assert got["weekly"]["days"] == ["mon", "wed"] and got["every"]["every_hours"] == 6
    assert len(cron(env)) == 2


@pytest.mark.parametrize("form,message", [
    ({"flow": ["db_smoke"], "kind": "daily", "at": "25:00"}, "25:00"),
    ({"flow": ["no_such_flow_zz"], "kind": "daily", "at": "09:00"}, "no_such_flow_zz"),
    ({"flow": [], "kind": "daily", "at": "09:00"}, "flow"),
    ({"flow": ["db_smoke"], "kind": "weekly", "at": "09:00"}, "day"),
    ({"flow": ["db_smoke"], "kind": "every", "at": "00:00", "every_hours": "5"}, "1, 2, 3, 4, 6, 8, 12"),
    ({"flow": ["db_smoke"], "kind": "every", "at": "00:00", "every_hours": "x"}, "every_hours"),
    ({"flow": ["db_smoke"], "kind": "hourly", "at": "09:00"}, "kind"),
])
def test_a_refusal_is_400_with_the_error_and_the_input_kept(env, ui, message, form):
    form = {"label": "Keep me", **form}
    r = post(ui, "/schedules", form)
    assert r.status_code == 400
    assert "callout--bad" in r.text and message in r.text
    assert 'value="Keep me"' in r.text
    assert rows() == [] and cron(env) == []


def test_a_refused_form_keeps_the_time_the_flows_and_the_days(env, ui):
    r = post(ui, "/schedules", {"flow": ["db_smoke"], "kind": "weekly", "at": "25:00",
                                "day": ["tue", "fri"], "every_hours": "8"})
    assert r.status_code == 400
    assert 'value="25:00"' in r.text
    for name, value in (("flow", "db_smoke"), ("day", "tue"), ("day", "fri"), ("kind", "weekly")):
        box = re.search(rf'<input[^>]*name="{name}"[^>]*value="{value}"[^>]*>', r.text).group(0)
        assert "checked" in box
    assert re.search(r'<option[^>]*value="8"[^>]*selected', r.text)
    assert not re.search(r'name="day"[^>]*value="mon"[^>]*checked', r.text)


def test_a_form_that_is_too_big_or_unusable_is_400(env, ui):
    assert post(ui, "/schedules", {"label": "x" * 70000}).status_code == 400
    r = ui.post("/schedules", content=b"\xff\xfe=\xff", headers={
        "Origin": ORIGIN, "Content-Type": "application/x-www-form-urlencoded"})
    assert r.status_code == 400


# ── edit ─────────────────────────────────────────────────────────────────────

def test_edit_shows_the_form_filled_in(env, ui):
    s = add(["db_smoke"], "weekly", at="07:30", days=["mon", "wed"], label="Morning checks")
    r = ui.get(f"/schedules/{s['id']}/edit")
    assert r.status_code == 200
    assert 'value="Morning checks"' in r.text and 'value="07:30"' in r.text
    assert f'action="/schedules/{s["id"]}"' in r.text
    for name, value in (("flow", "db_smoke"), ("day", "mon"), ("day", "wed"), ("kind", "weekly")):
        box = re.search(rf'<input[^>]*name="{name}"[^>]*value="{value}"[^>]*>', r.text).group(0)
        assert "checked" in box
    assert not re.search(r'name="day"[^>]*value="tue"[^>]*checked', r.text)


def test_a_schedule_removed_between_the_two_reads_is_404_not_500(env, ui, monkeypatch):
    from stepper import agent_api
    s = add(["db_smoke"], "daily", at="07:30")
    real = agent_api.list_schedules
    calls = []

    def vanishing(**kw):
        calls.append(1)
        got = real(**kw)
        return got if len(calls) == 1 else {**got, "schedules": []}
    monkeypatch.setattr(agent_api, "list_schedules", vanishing)
    assert ui.get(f"/schedules/{s['id']}/edit").status_code == 404
    calls.clear()
    assert post(ui, f"/schedules/{s['id']}/delete").status_code == 404


def test_saving_an_edit_replaces_the_schedule_and_the_job(env, ui):
    s = add(["db_smoke"], "daily", at="09:00")
    r = post(ui, f"/schedules/{s['id']}", {"label": "Later", "flow": ["noop_smoke"],
                                           "kind": "daily", "at": "10:30"})
    assert r.status_code == 303 and r.headers["location"] == "/schedules"
    (got,) = rows()
    assert got["id"] == s["id"] and got["at"] == "10:30" and got["flows"] == ["noop_smoke"]
    (line,) = cron(env)
    assert line.startswith("30 10 * * * ")


def test_a_refused_edit_is_400_in_the_edit_form_and_changes_nothing(env, ui):
    s = add(["db_smoke"], "daily", at="09:00")
    r = post(ui, f"/schedules/{s['id']}", {"flow": ["db_smoke"], "kind": "daily", "at": "99:99"})
    assert r.status_code == 400 and "99:99" in r.text
    assert f'action="/schedules/{s["id"]}"' in r.text
    assert rows()[0]["at"] == "09:00"


# ── pause, resume, delete ────────────────────────────────────────────────────

def test_pause_and_resume_flip_the_schedule_and_its_line(env, ui):
    s = add(["db_smoke"], "daily", at="09:00")
    r = post(ui, f"/schedules/{s['id']}/pause")
    assert r.status_code == 303 and r.headers["location"] == "/schedules"
    assert cron(env) == [] and rows()[0]["paused"] is True
    r = post(ui, f"/schedules/{s['id']}/resume")
    assert r.status_code == 303 and r.headers["location"] == "/schedules"
    assert len(cron(env)) == 1 and rows()[0]["paused"] is False


def test_delete_confirms_then_removes_the_schedule_and_the_job(env, ui):
    s = add(["db_smoke"], "daily", at="09:00", label="Morning checks")
    r = post(ui, f"/schedules/{s['id']}/delete")
    assert r.status_code == 200
    assert "Cancel" in r.text and "Morning checks" in r.text
    assert 'name="confirm" value="yes"' in r.text and 'class="sidebar"' in r.text
    assert len(rows()) == 1 and len(cron(env)) == 1
    r = post(ui, f"/schedules/{s['id']}/delete", {"confirm": "yes"})
    assert r.status_code == 303 and r.headers["location"] == "/schedules"
    assert rows() == [] and cron(env) == []


# ── unknown ids ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path,method", [
    ("/schedules/0badc0de/edit", "get"), ("/schedules/0badc0de", "post"),
    ("/schedules/0badc0de/pause", "post"), ("/schedules/0badc0de/resume", "post"),
    ("/schedules/0badc0de/delete", "post"),
    ("/schedules/ZZZZZZZZ/edit", "get"), ("/schedules/0BADC0DE/edit", "get"),
    ("/schedules/0badc0de1/edit", "get"), ("/schedules/..%2f..%2fx/edit", "get"),
    ("/schedules/ZZZZZZZZ/delete", "post"),
])
def test_an_unknown_or_malformed_id_is_404(env, ui, path, method):
    add(["db_smoke"], "daily", at="09:00")
    r = ui.get(path) if method == "get" else post(ui, path, {"confirm": "yes", "flow": "db_smoke",
                                                             "kind": "daily", "at": "09:00"})
    assert r.status_code == 404
    assert len(rows()) == 1 and len(cron(env)) == 1


# ── the gate ─────────────────────────────────────────────────────────────────

def _posts(sid):
    body = {"flow": ["db_smoke"], "kind": "daily", "at": "09:00", "confirm": "yes"}
    return [("/schedules", body), (f"/schedules/{sid}", body), (f"/schedules/{sid}/pause", {}),
            (f"/schedules/{sid}/resume", {}), (f"/schedules/{sid}/delete", {"confirm": "yes"})]


def test_every_post_needs_the_cookie_and_the_origin_and_the_host(env, ui, secret):
    s = add(["db_smoke"], "daily", at="09:00")
    bare = _client(secret, with_cookie=False)
    for path, body in _posts(s["id"]):
        assert ui.post(path, data=body, headers={"Origin": "http://evil.example"}).status_code == 403
        assert ui.post(path, data=body).status_code == 403
        assert bare.post(path, data=body, headers={"Origin": ORIGIN}).status_code == 403
        assert ui.post(path, data=body, headers={"Origin": ORIGIN,
                                                 "Host": "evil.example:8765"}).status_code == 400
    assert len(rows()) == 1 and rows()[0]["paused"] is False and len(cron(env)) == 1
    assert bare.get("/schedules").status_code == 403
