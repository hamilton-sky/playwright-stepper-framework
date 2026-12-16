"""The UI's delete routes: confirmation first, then delete; refusals; the gate; the buttons."""
import json
import re
import secrets
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from stepper import agent_api
from stepper.bootstrap import project
from stepper.engine.reporter import run_lock
from stepper.schedules import store
from stepper.ui.app import create_app

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
RUN_A = "2026-12-14_15-28-03_db_smoke_001"
RUN_B = "2026-12-14_16-00-00_sd_happy_path_001"
RUN_C = "2026-12-14_17-00-00_db_smoke_001"


@pytest.fixture
def env(tmp_path, monkeypatch):
    folder, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    return SimpleNamespace(tmp=tmp_path, proj=folder, reports=folder / "reports")


@pytest.fixture
def secret():
    return secrets.token_urlsafe(32)


@pytest.fixture
def ui(env, secret):
    c = TestClient(create_app(port=PORT, token=secret), base_url=ORIGIN, follow_redirects=False)
    c.cookies.set("stepper_ui", secret)
    return c


@pytest.fixture
def locked():
    held = []

    def hold(run):
        held.append(run_lock.hold(run / "run.lock"))
    yield hold
    for h in held:
        run_lock.release(h)


def make_run(env, run_id=RUN_A, shots=("step_01.png",)):
    run = env.reports / run_id
    (run / "screenshots").mkdir(parents=True)
    (run / "logs").mkdir()
    label = re.match(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_(.+)_\d{3}$", run_id).group(1)
    steps = [{"num": 1, "action": "noop_set", "description": "x", "status": "passed",
              "duration_ms": 1, "screenshots": list(shots), "error": ""}]
    (run / "results.json").write_text(json.dumps({"test_id": run_id, "steps": steps}))
    (run / "summary.json").write_text(json.dumps({
        "suite": label, "started_at": "2026-12-14T15:28:03", "total_steps": 1, "passed": 1,
        "failed": 0, "skipped": 0, "total_duration_ms": 1}))
    for s in shots:
        (run / "screenshots" / s).write_bytes(b"\x89PNG")
    (run / "logs" / "run.log").write_text("line\n")
    return run


def project_flow(name="my_noop_flow"):
    r = agent_api.save_flow({"steps": [{"action": "noop_set", "description": "store a count",
                                        "extra": {"key": "widgets", "value": 3}}]}, name, "noop")
    assert r.get("saved"), r
    from pathlib import Path
    return Path(r["path"])


def schedule(env, flows, sid="abcd1234", label=None):
    entry = {"id": sid, "kind": "daily", "at": "09:00", "flows": list(flows)}
    if label:
        entry["label"] = label
    store.edit(env.proj, lambda es: [*es, entry])


def post(client, path, data=None, **headers):
    h = {"Origin": ORIGIN}
    h.update(headers)
    return client.post(path, data=data or {}, headers=h)


def shot(run_id, name="step_01.png"):
    return f"/runs/{run_id}/screenshots/{name}/delete"


# ── without confirm: the confirmation page, nothing deleted ───────────────────

def test_runs_without_confirm_ask_and_delete_nothing(env, ui):
    runs = [make_run(env, i) for i in (RUN_A, RUN_B, RUN_C)]
    r = post(ui, "/reports/delete", {"run": [RUN_A, RUN_B]})
    assert r.status_code == 200
    assert "Delete 2 run reports?" in r.text
    assert RUN_A in r.text and RUN_B in r.text and RUN_C not in r.text
    assert "cannot be undone" in r.text and "Cancel" in r.text
    assert 'name="confirm" value="yes"' in r.text
    assert r.text.count('name="run"') == 2
    assert 'action="/reports/delete"' in r.text
    assert 'class="sidebar"' in r.text
    assert all(x.is_dir() for x in runs)


def test_one_run_without_confirm_asks(env, ui):
    run = make_run(env)
    r = post(ui, f"/runs/{RUN_A}/delete")
    assert r.status_code == 200 and "Delete run report?" in r.text and RUN_A in r.text
    assert f'action="/runs/{RUN_A}/delete"' in r.text and run.is_dir()


def test_screenshot_without_confirm_asks(env, ui):
    run = make_run(env)
    r = post(ui, shot(RUN_A))
    assert r.status_code == 200 and "Delete screenshot step_01.png?" in r.text
    assert (run / "screenshots" / "step_01.png").is_file()


def test_flow_without_confirm_asks(env, ui):
    path = project_flow()
    r = post(ui, "/flows/my_noop_flow/delete")
    assert r.status_code == 200 and "Delete flow my_noop_flow?" in r.text and path.is_file()


def test_a_refusal_comes_before_the_confirmation_page(env, ui, locked):
    run = make_run(env)
    for path, code in [("/runs/2026-01-01_00-00-00_missing_001/delete", 404),
                       (shot(RUN_A, "missing.png"), 404),
                       ("/flows/no_such_flow/delete", 404),
                       ("/flows/db_smoke/delete", 403),
                       ("/runs/not_a_run/delete", 400)]:
        r = post(ui, path)
        assert r.status_code == code and "cannot be undone" not in r.text, path
    r = post(ui, "/reports/delete", {"run": ["2026-01-01_00-00-00_missing_001"]})
    assert r.status_code == 404 and "cannot be undone" not in r.text
    locked(run)
    assert post(ui, f"/runs/{RUN_A}/delete").status_code == 409
    assert (run / "screenshots" / "step_01.png").is_file()


def test_the_confirmation_page_escapes_what_it_names(env, ui):
    r = post(ui, "/runs/%3Cscript%3Ealert(1)%3C%2Fscript%3E/delete")
    assert "<script>alert" not in r.text


# ── with confirm=yes ──────────────────────────────────────────────────────────

def test_confirmed_multi_delete_redirects_to_reports(env, ui):
    for i in (RUN_A, RUN_B, RUN_C):
        make_run(env, i)
    r = post(ui, "/reports/delete", {"run": [RUN_A, RUN_B], "confirm": "yes"})
    assert r.status_code == 303 and r.headers["location"] == "/reports"
    page = ui.get("/reports").text
    assert RUN_A not in page and RUN_B not in page and RUN_C in page


def test_confirmed_run_delete(env, ui):
    make_run(env)
    r = post(ui, f"/runs/{RUN_A}/delete", {"confirm": "yes"})
    assert r.status_code == 303 and r.headers["location"] == "/reports"
    assert not (env.reports / RUN_A).exists()


def test_confirmed_screenshot_delete(env, ui):
    run = make_run(env, shots=("step_01.png", "step_02.png"))
    r = post(ui, shot(RUN_A), {"confirm": "yes"})
    assert r.status_code == 303 and r.headers["location"] == f"/runs/{RUN_A}"
    assert not (run / "screenshots" / "step_01.png").exists()
    assert (run / "screenshots" / "step_02.png").is_file()
    page = ui.get(f"/runs/{RUN_A}").text
    assert "step_01.png" not in page and "step_02.png" in page


def test_confirmed_flow_delete(env, ui):
    path = project_flow()
    r = post(ui, "/flows/my_noop_flow/delete", {"confirm": "yes"})
    assert r.status_code == 303 and r.headers["location"] == "/flows"
    assert not path.exists() and "my_noop_flow" not in ui.get("/flows").text


def test_confirm_other_than_yes_does_not_delete(env, ui):
    run = make_run(env)
    r = post(ui, f"/runs/{RUN_A}/delete", {"confirm": "no"})
    assert r.status_code == 200 and run.is_dir()


# ── refusals ──────────────────────────────────────────────────────────────────

def test_a_running_run_is_409(env, ui, locked):
    run = make_run(env)
    locked(run)
    r = post(ui, f"/runs/{RUN_A}/delete", {"confirm": "yes"})
    assert r.status_code == 409 and "still running" in r.text and run.is_dir()
    r = post(ui, shot(RUN_A), {"confirm": "yes"})
    assert r.status_code == 409 and (run / "screenshots" / "step_01.png").is_file()


def test_a_shipped_flow_is_403(env, ui):
    r = post(ui, "/flows/db_smoke/delete", {"confirm": "yes"})
    assert r.status_code == 403 and "ships with Stepper" in r.text


def test_a_flow_used_by_a_schedule_is_409_naming_it(env, ui):
    path = project_flow()
    schedule(env, ["my_noop_flow"], "aaaaaaaa", "Nightly")
    r = post(ui, "/flows/my_noop_flow/delete", {"confirm": "yes"})
    assert r.status_code == 409 and "aaaaaaaa" in r.text and "Nightly" in r.text
    assert path.is_file()


def test_malformed_is_400_and_unknown_is_404(env, ui):
    run = make_run(env)
    for path, data in [("/runs/not_a_run/delete", {"confirm": "yes"}),
                       (shot(RUN_A, "notes.txt"), {"confirm": "yes"}),
                       ("/reports/delete", {"confirm": "yes"}),
                       ("/reports/delete", {"run": ["nope"], "confirm": "yes"}),
                       ("/reports/delete", {"run": [RUN_A] * 201})]:
        assert post(ui, path, data).status_code == 400, path
    for path in ("/runs/2026-01-01_00-00-00_missing_001/delete", shot(RUN_A, "missing.png"),
                 "/flows/no_such_flow/delete"):
        assert post(ui, path, {"confirm": "yes"}).status_code == 404, path
    assert run.is_dir() and (run / "screenshots" / "step_01.png").is_file()


def test_an_oversized_body_is_400(env, ui):
    r = post(ui, "/reports/delete", {"run": [RUN_A], "junk": "x" * 70000})
    assert r.status_code == 400


def test_a_symlinked_run_is_refused(env, ui):
    outside = env.tmp / "elsewhere"
    outside.mkdir()
    (outside / "keep.txt").write_text("x")
    (env.reports / RUN_A).symlink_to(outside, target_is_directory=True)
    r = post(ui, f"/runs/{RUN_A}/delete", {"confirm": "yes"})
    assert r.status_code == 400
    assert (outside / "keep.txt").is_file()


def test_multi_delete_with_one_running_lists_both_halves(env, ui, locked):
    a, c = make_run(env, RUN_A), make_run(env, RUN_C)
    live = make_run(env, RUN_B)
    locked(live)
    r = post(ui, "/reports/delete", {"run": [RUN_A, RUN_B, RUN_C], "confirm": "yes"})
    assert r.status_code == 409
    assert RUN_A in r.text and RUN_B in r.text and RUN_C in r.text
    assert "still running" in r.text and 'class="sidebar"' in r.text
    assert not a.exists() and not c.exists() and live.is_dir()


def test_multi_delete_where_all_are_unknown_is_404(env, ui):
    r = post(ui, "/reports/delete", {"run": [RUN_A], "confirm": "yes"})
    assert r.status_code == 404


# ── the gate ──────────────────────────────────────────────────────────────────

ROUTES = [("/reports/delete", {"run": [RUN_A]}), (f"/runs/{RUN_A}/delete", {}),
          (shot(RUN_A), {}), ("/flows/my_noop_flow/delete", {})]


@pytest.mark.parametrize("path,data", ROUTES)
def test_every_delete_route_is_a_post_behind_the_gate(env, ui, secret, path, data):
    make_run(env)
    flow = project_flow()
    body = {**data, "confirm": "yes"}
    assert post(ui, path, data).status_code == 200
    assert ui.get(path).status_code == 405
    assert ui.post(path, data=body, headers={"Origin": "http://evil.example"}).status_code == 403
    assert ui.post(path, data=body).status_code == 403
    bare = TestClient(create_app(port=PORT, token=secret), base_url=ORIGIN, follow_redirects=False)
    assert bare.post(path, data=body, headers={"Origin": ORIGIN}).status_code == 403
    assert ui.post(path, data=body, headers={"Origin": ORIGIN, "Host": "evil.example:8765"}
                   ).status_code == 400
    assert (env.reports / RUN_A / "screenshots" / "step_01.png").is_file() and flow.is_file()


# ── the buttons ───────────────────────────────────────────────────────────────

def test_reports_page_buttons(env, ui):
    make_run(env, RUN_A)
    make_run(env, RUN_B)
    t = ui.get("/reports").text
    assert "Delete selected" in t and 'action="/reports/delete"' in t
    boxes = [b for b in re.findall(r'<input[^>]*type="checkbox"[^>]*>', t) if 'name="run"' in b]
    assert {re.search(r'value="([^"]+)"', b).group(1) for b in boxes} == {RUN_A, RUN_B}
    # cards keep the select box; the per-run Delete button lives in the list view
    lt = ui.get("/reports?view=list").text
    for rid in (RUN_A, RUN_B):
        assert f'action="/runs/{rid}/delete"' not in t
        assert f'action="/runs/{rid}/delete"' in lt
        assert f'aria-label="Delete report {rid}"' in lt


def test_run_page_buttons_sit_outside_the_screenshot_links(env, ui):
    make_run(env, shots=("step_01.png", "step_02.png"))
    t = ui.get(f"/runs/{RUN_A}").text
    assert f'action="/runs/{RUN_A}/delete"' in t
    for n in ("step_01.png", "step_02.png"):
        assert f'action="{shot(RUN_A, n)}"' in t
        assert f'aria-label="Delete screenshot {n}"' in t
    for a in re.findall(r"<a\b.*?</a>", t, re.S):
        assert "<form" not in a and "<button" not in a


def test_flows_page_delete_only_on_project_flows(env, ui):
    project_flow()
    t = ui.get("/flows").text
    assert 'action="/flows/my_noop_flow/delete"' in t
    assert 'aria-label="Delete flow my_noop_flow"' in t
    assert "/flows/db_smoke/delete" not in t and "/flows/noop_smoke/delete" not in t
