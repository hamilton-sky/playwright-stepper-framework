"""Story 4: Manage schedules on the Schedules page."""
import json
import re

import pytest

from conftest import ORIGIN, RUN_A, add_cli, make_run, post


def api():
    from stepper import agent_api
    return agent_api


def add(flows=("db_smoke",), kind="daily", **kw):
    r = api().add_schedule(list(flows), kind, **kw)
    assert r.get("added") is True, r
    return r["schedule"]


def cron(env):
    if not env.table.exists():
        return []
    return [l for l in env.table.read_text().splitlines() if "stepper-schedule:" in l]


def write_last(env, sid, run_id, status="passed", at="2026-12-15T09:00:04"):
    env.schedules_dir.mkdir(exist_ok=True)
    (env.schedules_dir / f"{sid}.last.json").write_text(json.dumps(
        {"at": at, "status": status,
         "runs": [{"flow": "db_smoke", "run_id": run_id, "status": status}]}))


# The sidebar has a Schedules link between Reports and Live, with its own icon, shown like
# the others (dark theme, label hidden when the sidebar is collapsed).
def test_sidebar_has_schedules_between_reports_and_live(env, ui):
    text = ui.get("/flows").text
    nav = re.search(r'<nav class="nav".*?</nav>', text, re.S).group(0)
    hrefs = re.findall(r'<a href="(/[a-z]+)"', nav)
    assert hrefs == ["/flows", "/reports", "/schedules", "/live"]
    link = re.search(r'<a href="/schedules".*?</a>', nav, re.S).group(0)
    assert '<span class="label">Schedules</span>' in link
    icon = re.search(r'<use href="(#[^"]+)"', link).group(1)
    others = re.findall(r'<use href="(#[^"]+)"', nav)
    assert others.count(icon) == 1
    assert f'id="{icon[1:]}"' in text            # the icon's symbol is defined on the page


# `/schedules` lists each schedule: label, kind and time in words, its flows, ...
def test_schedules_page_lists_label_kind_time_and_flows_in_words(env, ui):
    add(["db_smoke", "noop_smoke"], "daily", at="09:00", label="Morning checks")
    add(["db_smoke"], "weekly", at="07:30", days=["mon", "wed"])
    add(["noop_smoke"], "every", at="00:15", every_hours=6)
    r = ui.get("/schedules")
    assert r.status_code == 200
    t = r.text
    assert "Morning checks" in t
    assert "Daily at 09:00" in t
    assert "Mon, Wed at 07:30" in t
    assert "Every 6 hours from 00:15" in t
    assert "db_smoke" in t and "noop_smoke" in t


# the next run time (absolute, plus a relative "in 5 min", "in 9 h", "in 2 days")
def test_schedules_page_shows_the_next_run_absolute_and_relative(env, ui):
    s = add(["db_smoke"], "every", at="00:00", every_hours=1)
    absolute = s["next_run"].replace("T", " ")[:16]
    t = ui.get("/schedules").text
    assert absolute in t
    assert re.search(r"in \d+ (min|h)\b", t), t


def test_a_far_off_next_run_is_described_in_days(env, ui):
    add(["db_smoke"], "weekly", at="07:30", days=["mon", "tue", "wed", "thu", "fri", "sat", "sun"])
    t = ui.get("/schedules").text
    assert re.search(r"in \d+ (min|h|days?)\b", t)


# "Paused" when paused, "Paused" instead of the next run time.
def test_a_paused_schedule_shows_paused_not_a_next_run(env, ui):
    s = add(["db_smoke"], "daily", at="09:00")
    api().pause_schedule(s["id"])
    t = ui.get("/schedules").text
    assert "Paused" in t
    assert not re.search(r"\d{4}-\d{2}-\d{2} 09:00", t)
    assert f'action="/schedules/{s["id"]}/resume"' in t
    assert f'action="/schedules/{s["id"]}/pause"' not in t


# the last result as a status badge linking to that run's report (`/runs/<run_id>`), or
# "Not run yet".
def test_last_result_is_a_badge_linking_to_the_run(env, ui):
    make_run(env.proj, RUN_A)
    s = add(["db_smoke"], "daily", at="09:00")
    t = ui.get("/schedules").text
    assert "Not run yet" in t
    write_last(env, s["id"], RUN_A, "passed")
    t = ui.get("/schedules").text
    assert "Not run yet" not in t
    assert "Passed" in t
    assert f'href="/runs/{RUN_A}"' in t


def test_a_failed_last_result_shows_failed(env, ui):
    make_run(env.proj, RUN_A, status="failed")
    s = add(["db_smoke"], "daily", at="09:00")
    write_last(env, s["id"], RUN_A, "failed")
    t = ui.get("/schedules").text
    assert "Failed" in t and f'href="/runs/{RUN_A}"' in t


# "New schedule" opens a form: label (optional), flows (checkbox list of every flow name),
# kind (daily, weekly, every N hours), time, weekdays (weekly), N (every).
def test_the_new_schedule_form_has_every_field(env, ui):
    add(["db_smoke"], "daily", at="09:00")
    t = ui.get("/schedules").text
    assert 'href="/schedules/new"' in t and "New schedule" in t
    r = ui.get("/schedules/new")
    assert r.status_code == 200
    t = r.text
    assert 'action="/schedules"' in t
    assert 'name="label"' in t and 'name="at"' in t and 'name="every_hours"' in t
    kinds = re.findall(r'<input[^>]*name="kind"[^>]*>', t)
    assert {re.search(r'value="([^"]+)"', k).group(1) for k in kinds} == {"daily", "weekly", "every"}
    flows = re.findall(r'<input[^>]*type="checkbox"[^>]*name="flow"[^>]*>|'
                       r'<input[^>]*name="flow"[^>]*type="checkbox"[^>]*>', t)
    names = {re.search(r'value="([^"]+)"', f).group(1) for f in flows}
    listed = {f["name"] for f in api().list_flows(check_ready=False)["flows"]}
    assert names == listed and "db_smoke" in names
    days = re.findall(r'<input[^>]*name="day"[^>]*>', t)
    assert {re.search(r'value="([^"]+)"', d).group(1) for d in days} == \
        {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}
    for n in (1, 2, 3, 4, 6, 8, 12):
        assert re.search(rf'<option[^>]*value="{n}"', t)


# Saving with valid values installs the OS job and returns to `/schedules` showing it.
def test_saving_a_valid_form_installs_the_job_and_shows_it(env, ui):
    r = post(ui, "/schedules", {"label": "Morning checks", "flow": ["db_smoke", "noop_smoke"],
                                "kind": "daily", "at": "09:00"})
    assert r.status_code == 303 and r.headers["location"] == "/schedules"
    (s,) = api().list_schedules()["schedules"]
    assert s["flows"] == ["db_smoke", "noop_smoke"] and s["at"] == "09:00"
    assert s["label"] == "Morning checks"
    (line,) = cron(env)
    assert line.startswith("0 9 * * * ") and f"schedule fire {s['id']}" in line
    assert "Morning checks" in ui.get("/schedules").text


def test_saving_weekly_and_every_forms(env, ui):
    r = post(ui, "/schedules", {"flow": ["db_smoke"], "kind": "weekly", "at": "07:30",
                                "day": ["mon", "wed"]})
    assert r.status_code == 303
    r = post(ui, "/schedules", {"flow": ["db_smoke"], "kind": "every", "at": "00:15",
                                "every_hours": "6"})
    assert r.status_code == 303
    got = {s["kind"]: s for s in api().list_schedules()["schedules"]}
    assert got["weekly"]["days"] == ["mon", "wed"] and got["weekly"]["at"] == "07:30"
    assert got["every"]["every_hours"] == 6 and got["every"]["at"] == "00:15"
    assert len(cron(env)) == 2


# Invalid values re-show the form with the error and keep what was entered (status 400).
@pytest.mark.parametrize("form,message", [
    ({"label": "Morning checks", "flow": ["db_smoke"], "kind": "daily", "at": "25:00"}, "25:00"),
    ({"label": "Morning checks", "flow": [], "kind": "daily", "at": "09:00"}, "flow"),
    ({"label": "Morning checks", "flow": ["db_smoke"], "kind": "weekly", "at": "09:00"}, "day"),
    ({"label": "Morning checks", "flow": ["db_smoke"], "kind": "every", "at": "00:00",
      "every_hours": "5"}, "1, 2, 3, 4, 6, 8, 12"),
])
def test_invalid_values_reshow_the_form_with_the_error_and_the_input(env, ui, form, message):
    r = post(ui, "/schedules", form)
    assert r.status_code == 400
    assert message in r.text
    assert "Morning checks" in r.text
    assert 'name="label"' in r.text
    assert api().list_schedules()["schedules"] == []
    assert cron(env) == []


def test_invalid_form_keeps_the_time_and_checked_flows(env, ui):
    r = post(ui, "/schedules", {"flow": ["db_smoke"], "kind": "daily", "at": "25:00"})
    assert r.status_code == 400
    assert 'value="25:00"' in r.text
    box = re.search(r'<input[^>]*name="flow"[^>]*value="db_smoke"[^>]*>|'
                    r'<input[^>]*value="db_smoke"[^>]*name="flow"[^>]*>', r.text).group(0)
    assert "checked" in box


# Edit opens the same form filled in; saving replaces the schedule and its OS job.
def test_edit_opens_the_form_filled_in(env, ui):
    s = add(["db_smoke"], "daily", at="09:00", label="Morning checks")
    r = ui.get(f"/schedules/{s['id']}/edit")
    assert r.status_code == 200
    assert 'value="Morning checks"' in r.text and 'value="09:00"' in r.text
    assert f'action="/schedules/{s["id"]}"' in r.text
    box = re.search(r'<input[^>]*value="db_smoke"[^>]*>', r.text).group(0)
    assert "checked" in box


def test_edit_of_an_unknown_schedule_is_404(env, ui):
    s = add(["db_smoke"], "daily", at="09:00")
    assert ui.get(f"/schedules/{s['id']}/edit").status_code == 200
    assert ui.get("/schedules/0badc0de/edit").status_code == 404


def test_saving_an_edit_replaces_the_schedule_and_its_job(env, ui):
    s = add(["db_smoke"], "daily", at="09:00")
    r = post(ui, f"/schedules/{s['id']}", {"label": "Later", "flow": ["noop_smoke"],
                                           "kind": "daily", "at": "10:30"})
    assert r.status_code == 303 and r.headers["location"] == "/schedules"
    (got,) = api().list_schedules()["schedules"]
    assert got["id"] == s["id"] and got["at"] == "10:30" and got["flows"] == ["noop_smoke"]
    (line,) = cron(env)
    assert line.startswith("30 10 * * * ")


# Pause and Resume are one button each; Delete asks for confirmation as in Story 3.
def test_pause_and_resume_buttons(env, ui):
    s = add(["db_smoke"], "daily", at="09:00")
    t = ui.get("/schedules").text
    assert f'action="/schedules/{s["id"]}/pause"' in t
    assert f'action="/schedules/{s["id"]}/resume"' not in t
    r = post(ui, f"/schedules/{s['id']}/pause")
    assert r.status_code == 303 and r.headers["location"] == "/schedules"
    assert cron(env) == []
    assert api().list_schedules()["schedules"][0]["paused"] is True
    r = post(ui, f"/schedules/{s['id']}/resume")
    assert r.status_code == 303 and r.headers["location"] == "/schedules"
    assert len(cron(env)) == 1
    assert api().list_schedules()["schedules"][0]["paused"] is False


def test_delete_asks_first_then_removes_schedule_and_job(env, ui):
    s = add(["db_smoke"], "daily", at="09:00", label="Morning checks")
    t = ui.get("/schedules").text
    assert f'action="/schedules/{s["id"]}/delete"' in t
    r = post(ui, f"/schedules/{s['id']}/delete")
    assert r.status_code == 200
    assert "Cancel" in r.text and "Morning checks" in r.text
    assert len(api().list_schedules()["schedules"]) == 1 and len(cron(env)) == 1
    r = post(ui, f"/schedules/{s['id']}/delete", {"confirm": "yes"})
    assert r.status_code == 303 and r.headers["location"] == "/schedules"
    assert api().list_schedules()["schedules"] == [] and cron(env) == []


def test_every_row_has_edit_pause_and_delete(env, ui):
    s = add(["db_smoke"], "daily", at="09:00")
    t = ui.get("/schedules").text
    assert f'href="/schedules/{s["id"]}/edit"' in t and "Edit" in t
    assert "Pause" in t and "Delete" in t


# With no schedules the page says what schedules are and offers "New schedule".
def test_empty_page_explains_and_offers_new_schedule(env, ui):
    r = ui.get("/schedules")
    assert r.status_code == 200
    assert "No schedules yet" in r.text
    assert "scheduler" in r.text
    assert "New schedule" in r.text and 'href="/schedules/new"' in r.text


# Without a project folder the page shows the same "no project" message the other pages show.
def test_no_project_shows_the_no_project_message(env, ui, monkeypatch):
    from stepper.bootstrap import project
    monkeypatch.delenv("STEPPER_HOME")
    monkeypatch.chdir(env.tmp)
    monkeypatch.setattr(project, "is_source_checkout", lambda: False)
    r = ui.get("/schedules")
    assert r.status_code == 200
    assert "stepper init" in r.text
