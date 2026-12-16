"""Story 3: Delete from the UI with a confirmation."""
import re

import pytest

from conftest import (ORIGIN, RUN_A, RUN_B, RUN_C, add_cli, make_run, post, project_flow)


def _shot(run_id, name="step_01.png"):
    return f"/runs/{run_id}/screenshots/{name}/delete"


# The Reports page has a checkbox on each run and a "Delete selected" button. Each run
# row and the run report page have a Delete button. Each screenshot on the run report
# page has a Delete button.
def test_reports_page_has_checkboxes_delete_selected_and_row_delete_buttons(env, ui):
    make_run(env.proj, RUN_A)
    make_run(env.proj, RUN_B, status="failed")
    r = ui.get("/reports")
    assert r.status_code == 200
    assert "Delete selected" in r.text
    assert 'action="/reports/delete"' in r.text
    boxes = re.findall(r'<input[^>]*type="checkbox"[^>]*>', r.text)
    selecting = [b for b in boxes if 'name="run"' in b]
    assert len(selecting) == 2
    assert {re.search(r'value="([^"]+)"', b).group(1) for b in selecting} == {RUN_A, RUN_B}
    assert f'action="/runs/{RUN_A}/delete"' in r.text
    assert f'action="/runs/{RUN_B}/delete"' in r.text


def test_run_report_page_has_delete_for_the_run_and_each_screenshot(env, ui):
    make_run(env.proj, RUN_A, shots=("step_01.png", "step_02.png"))
    r = ui.get(f"/runs/{RUN_A}")
    assert r.status_code == 200
    assert f'action="/runs/{RUN_A}/delete"' in r.text
    assert f'action="{_shot(RUN_A, "step_01.png")}"' in r.text
    assert f'action="{_shot(RUN_A, "step_02.png")}"' in r.text


# Each flow on the Flows page that lives in the project folder has a Delete button; a
# shipped flow has none.
def test_flows_page_has_delete_only_for_project_flows(env, ui):
    project_flow("my_noop_flow")
    r = ui.get("/flows")
    assert r.status_code == 200
    assert 'action="/flows/my_noop_flow/delete"' in r.text
    assert "/flows/db_smoke/delete" not in r.text
    assert "/flows/noop_smoke/delete" not in r.text


# Every delete first shows a confirmation page in the UI's own layout naming what will be
# deleted, with Delete and Cancel. Nothing is deleted until Delete on that page is pressed.
def test_deleting_runs_asks_first_naming_every_id(env, ui):
    runs = [make_run(env.proj, i) for i in (RUN_A, RUN_B, RUN_C)]
    r = post(ui, "/reports/delete", {"run": [RUN_A, RUN_B]})
    assert r.status_code == 200
    for rid in (RUN_A, RUN_B):
        assert rid in r.text
    assert RUN_C not in r.text
    assert "Delete" in r.text and "Cancel" in r.text
    assert "cannot be undone" in r.text
    assert 'class="sidebar"' in r.text          # the UI's own layout
    assert all(run.is_dir() for run in runs)


def test_deleting_one_run_asks_first(env, ui):
    run = make_run(env.proj, RUN_A)
    r = post(ui, f"/runs/{RUN_A}/delete")
    assert r.status_code == 200
    assert RUN_A in r.text and "Cancel" in r.text and "Delete" in r.text
    assert run.is_dir()
    assert 'name="confirm"' in r.text and 'value="yes"' in r.text


def test_deleting_a_screenshot_asks_first_naming_it(env, ui):
    run = make_run(env.proj, RUN_A)
    r = post(ui, _shot(RUN_A))
    assert r.status_code == 200
    assert "step_01.png" in r.text and "Cancel" in r.text
    assert (run / "screenshots" / "step_01.png").is_file()


def test_deleting_a_flow_asks_first_naming_it(env, ui):
    path = project_flow("my_noop_flow")
    r = post(ui, "/flows/my_noop_flow/delete")
    assert r.status_code == 200
    assert "my_noop_flow" in r.text and "Cancel" in r.text
    assert path.is_file()


# After a confirmed delete the browser lands on the page the item was listed on (Reports,
# the run report, Flows), and the item is gone from it.
def test_confirmed_multi_delete_lands_on_reports_without_them(env, ui):
    for i in (RUN_A, RUN_B, RUN_C):
        make_run(env.proj, i)
    r = post(ui, "/reports/delete", {"run": [RUN_A, RUN_B], "confirm": "yes"})
    assert r.status_code == 303 and r.headers["location"] == "/reports"
    assert not (env.reports / RUN_A).exists() and not (env.reports / RUN_B).exists()
    page = ui.get("/reports").text
    assert RUN_A not in page and RUN_B not in page and RUN_C in page


def test_confirmed_run_delete_lands_on_reports(env, ui):
    make_run(env.proj, RUN_A)
    r = post(ui, f"/runs/{RUN_A}/delete", {"confirm": "yes"})
    assert r.status_code == 303 and r.headers["location"] == "/reports"
    assert not (env.reports / RUN_A).exists()
    assert RUN_A not in ui.get("/reports").text


def test_confirmed_screenshot_delete_lands_on_the_run_report(env, ui):
    run = make_run(env.proj, RUN_A, shots=("step_01.png", "step_02.png"))
    r = post(ui, _shot(RUN_A), {"confirm": "yes"})
    assert r.status_code == 303 and r.headers["location"] == f"/runs/{RUN_A}"
    assert not (run / "screenshots" / "step_01.png").exists()
    assert (run / "screenshots" / "step_02.png").is_file()
    page = ui.get(f"/runs/{RUN_A}").text
    assert "step_01.png" not in page and "step_02.png" in page


def test_confirmed_flow_delete_lands_on_flows(env, ui):
    path = project_flow("my_noop_flow")
    r = post(ui, "/flows/my_noop_flow/delete", {"confirm": "yes"})
    assert r.status_code == 303 and r.headers["location"] == "/flows"
    assert not path.exists()
    assert "my_noop_flow" not in ui.get("/flows").text


# A refusal shows the reason on the error page (409 for "running" or "in use", 403 for a
# shipped flow, 400 for a malformed request, 404 for an unknown item), deletes nothing.
def test_a_running_run_is_refused_with_409(env, ui, running):
    run = running(RUN_A)
    r = post(ui, f"/runs/{RUN_A}/delete", {"confirm": "yes"})
    assert r.status_code == 409
    assert "running" in r.text
    assert run.is_dir()


def test_a_screenshot_of_a_running_run_is_refused_with_409(env, ui, running):
    run = running(RUN_A)
    r = post(ui, _shot(RUN_A), {"confirm": "yes"})
    assert r.status_code == 409 and "running" in r.text
    assert (run / "screenshots" / "step_01.png").is_file()


def test_a_shipped_flow_is_refused_with_403(env, ui):
    r = post(ui, "/flows/db_smoke/delete", {"confirm": "yes"})
    assert r.status_code == 403
    assert "ships with Stepper" in r.text


def test_a_flow_used_by_a_schedule_is_refused_with_409(env, ui):
    path = project_flow("my_noop_flow")
    sid = add_cli(env, "my_noop_flow", label="Nightly")
    r = post(ui, "/flows/my_noop_flow/delete", {"confirm": "yes"})
    assert r.status_code == 409
    assert sid in r.text and "Nightly" in r.text
    assert path.is_file()


def test_a_malformed_request_is_400_and_an_unknown_item_404(env, ui):
    run = make_run(env.proj, RUN_A)
    assert post(ui, "/runs/not_a_run/delete", {"confirm": "yes"}).status_code == 400
    assert post(ui, _shot(RUN_A, "notes.txt"), {"confirm": "yes"}).status_code == 400
    assert post(ui, "/reports/delete", {"confirm": "yes"}).status_code == 400
    assert post(ui, "/reports/delete", {"run": ["nope"], "confirm": "yes"}).status_code == 400
    assert post(ui, "/runs/2026-01-01_00-00-00_missing_001/delete",
                {"confirm": "yes"}).status_code == 404
    assert post(ui, _shot(RUN_A, "missing.png"), {"confirm": "yes"}).status_code == 404
    assert post(ui, "/flows/no_such_flow/delete", {"confirm": "yes"}).status_code == 404
    assert run.is_dir() and (run / "screenshots" / "step_01.png").is_file()


def test_a_symlinked_run_is_refused_and_nothing_is_deleted(env, ui):
    outside = env.tmp / "elsewhere"
    outside.mkdir()
    (outside / "keep.txt").write_text("x")
    (env.reports / RUN_A).symlink_to(outside, target_is_directory=True)
    r = post(ui, f"/runs/{RUN_A}/delete", {"confirm": "yes"})
    assert r.status_code in (400, 403, 409)
    assert (outside / "keep.txt").is_file()


# Multi-select delete with one running run among several: the others are deleted; a 409
# page lists what was deleted and the refused id with its reason.
def test_multi_select_with_one_running_run(env, ui, running):
    a = make_run(env.proj, RUN_A)
    c = make_run(env.proj, RUN_C)
    live = running(RUN_B)
    r = post(ui, "/reports/delete", {"run": [RUN_A, RUN_B, RUN_C], "confirm": "yes"})
    assert r.status_code == 409
    for rid in (RUN_A, RUN_B, RUN_C):
        assert rid in r.text
    assert "running" in r.text
    assert not a.exists() and not c.exists() and live.is_dir()


# Every delete route is a POST behind the UI's existing gate: no cookie is 403, a foreign
# or missing Origin is 403, a foreign Host is 400.
ROUTES = [
    ("/reports/delete", {"run": [RUN_A]}),
    (f"/runs/{RUN_A}/delete", {}),
    (_shot(RUN_A), {}),
    ("/flows/my_noop_flow/delete", {}),
    ("/schedules/0badc0de/delete", {}),
]


@pytest.mark.parametrize("path,data", ROUTES)
def test_delete_routes_are_posts_behind_the_gate(env, ui, secret, path, data):
    from starlette.testclient import TestClient
    from stepper.ui.app import create_app
    make_run(env.proj, RUN_A)
    project_flow("my_noop_flow")
    sid = add_cli(env, "db_smoke")
    path = path.replace("0badc0de", sid)
    # the route exists, and a GET is not a way to delete
    assert post(ui, path, data).status_code == 200
    assert ui.get(path).status_code == 405
    # foreign or missing Origin
    assert ui.post(path, data={**data, "confirm": "yes"}, headers={"Origin": "http://evil.example"}).status_code == 403
    assert ui.post(path, data={**data, "confirm": "yes"}).status_code == 403
    # no cookie
    bare = TestClient(create_app(port=8765, token=secret), base_url=ORIGIN, follow_redirects=False)
    assert bare.post(path, data={**data, "confirm": "yes"}, headers={"Origin": ORIGIN}).status_code == 403
    # foreign Host
    assert ui.post(path, data={**data, "confirm": "yes"},
                   headers={"Origin": ORIGIN, "Host": "evil.example:8765"}).status_code == 400
    assert (env.reports / RUN_A).is_dir()
    assert (env.proj / "domains" / "noop" / "workflows" / "my_noop_flow.json").is_file()
