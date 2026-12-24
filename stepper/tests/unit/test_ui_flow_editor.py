"""The flow editor: safe saving, hidden secrets, and the edit, check and save routes."""
import json
import os
import re
import secrets
import stat
from pathlib import Path

import pytest
from starlette.testclient import TestClient

import stepper.bootstrap.project as project
from stepper import agent_api
from stepper.engine.reporter.redact import MASK
from stepper.ui.app import MAX_FLOW_BYTES, create_app
from stepper.ui.flow_editor import check_text, draft_text, free_name, hide_secrets, panel_actions
from stepper.ui.security import COOKIE

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
FLOW = {"name": "Mine", "steps": [
    {"action": "noop_set", "description": "store", "extra": {"key": "n", "value": 3}}]}


@pytest.fixture
def home(tmp_path, monkeypatch):
    made, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(made))
    assert agent_api.save_flow(FLOW, "my_flow", "noop")["saved"]
    return made


@pytest.fixture
def client(home):
    token = secrets.token_urlsafe(16)
    with TestClient(create_app(port=PORT, token=token), base_url=ORIGIN) as c:
        c.cookies.set(COOKIE, token)
        yield c


def flow_file(home, name="my_flow"):
    return home / "domains" / "noop" / "workflows" / f"{name}.json"


def post(client, url, body, **headers):
    return client.post(url, json=body, headers={"Origin": ORIGIN, **headers})


# ── save_flow ─────────────────────────────────────────────────────────────────

def test_a_file_that_changed_since_it_was_read_is_not_overwritten(home):
    version = agent_api.read_flow("my_flow")["version"]
    flow_file(home).write_text(json.dumps({**FLOW, "name": "Theirs"}))
    theirs = flow_file(home).read_bytes()
    got = agent_api.save_flow(FLOW, "my_flow", "noop", replace=True, expected_version=version)
    assert (got["saved"], got["code"]) == (False, "changed")
    assert flow_file(home).read_bytes() == theirs


def test_a_file_that_is_gone_counts_as_changed(home):
    version = agent_api.read_flow("my_flow")["version"]
    flow_file(home).unlink()
    got = agent_api.save_flow(FLOW, "my_flow", "noop", replace=True, expected_version=version)
    assert got["code"] == "changed"
    assert not flow_file(home).exists()


def test_the_version_a_save_answers_is_the_one_the_next_read_gives(home):
    version = agent_api.read_flow("my_flow")["version"]
    got = agent_api.save_flow({**FLOW, "name": "B"}, "my_flow", "noop", replace=True,
                              expected_version=version)
    assert got["saved"] and got["version"] != version
    assert got["version"] == agent_api.read_flow("my_flow")["version"]


def test_a_write_that_fails_leaves_the_old_file_and_no_leftovers(home, monkeypatch):
    before = flow_file(home).read_bytes()

    def broken(*_):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(OSError, match="disk full"):
        agent_api.save_flow({**FLOW, "name": "B"}, "my_flow", "noop", replace=True)
    assert flow_file(home).read_bytes() == before
    assert [p.name for p in flow_file(home).parent.iterdir()] == ["my_flow.json"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_a_save_keeps_the_files_mode(home):
    flow_file(home).chmod(0o640)
    assert agent_api.save_flow({**FLOW, "name": "B"}, "my_flow", "noop", replace=True)["saved"]
    assert stat.S_IMODE(flow_file(home).stat().st_mode) == 0o640


def test_a_masked_value_is_never_saved(home):
    flow = json.loads(json.dumps(FLOW))
    flow["steps"][0]["extra"]["value"] = f"{MASK} 1"
    got = agent_api.save_flow(flow, "my_flow", "noop", replace=True)
    assert (got["code"], got["paths"]) == ("masked", ["steps[0].extra.value"])


# ── the text and its checks ───────────────────────────────────────────────────

def test_secrets_get_their_own_numbered_masks():
    flow = {"steps": [{"action": "x", "extra": {"password": "hunter2", "n": 1}},  # nosec B105 - a test value
                      {"action": "x", "extra": {"token": "tok", "password": "{{pw}}"}}]}  # nosec B105 - test values
    hidden, masks = hide_secrets(flow)
    text = draft_text(hidden)
    assert "hunter2" not in text and "tok\"" not in text and "{{pw}}" in text
    assert masks == {f"{MASK} 1": {"key": "password", "value": "hunter2"},
                     f"{MASK} 2": {"key": "token", "value": "tok"}}
    assert flow["steps"][0]["extra"]["password"] == "hunter2"  # nosec B105 - a test value


def test_check_names_the_line_and_the_step():
    assert check_text('{\n "steps": [\n}')["line"] == 3
    assert not check_text("[]")["ok"]
    bad = check_text(json.dumps({"steps": [FLOW["steps"][0], {"action": "noop_set", "description": "d"}]}))
    assert not bad["ok"]
    assert {p["step"] for p in bad["problems"]} == {1}
    assert check_text(json.dumps(FLOW)) == {"ok": True, "line": None, "problems": []}


def test_a_copy_gets_a_free_name():
    assert free_name("a", {"a"}) == "a_copy"
    assert free_name("a", {"a", "a_copy", "a_copy_2"}) == "a_copy_3"
    assert len(free_name("a" * 64, set())) <= 64


# ── the pages ─────────────────────────────────────────────────────────────────

def test_a_shipped_flow_offers_a_copy_and_your_own_an_edit(client):
    assert "Edit a copy</a>" in client.get("/flows/noop_smoke").text
    page = client.get("/flows/my_flow").text
    assert 'href="/flows/my_flow/edit"' in page and "Edit a copy" not in page


def test_the_edit_page_holds_the_text_and_no_open_secret(client, home):
    agent_api.save_flow({"steps": [{"action": "noop_set", "description": "</script><b>",
                                    "extra": {"key": "api_token", "value": 1}}],
                         "variables": {"password": "hunter2"}}, "secret_flow", "noop")  # nosec B105 - a test value
    page = client.get("/flows/secret_flow/edit").text
    assert "Show hidden values" in page
    area = re.search(r"<textarea id=\"fe-text\".*?</textarea>", page, re.S)[0]
    assert "hunter2" not in area and MASK in area
    assert "</script><b>" not in page
    assert client.get("/flows/no_such/edit").status_code == 404


def test_saving_your_own_flow(client, home):
    version = agent_api.read_flow("my_flow")["version"]
    text = json.dumps({**FLOW, "name": "Renamed"})
    got = post(client, "/flows/my_flow/save", {"text": text, "version": version})
    assert got.status_code == 200 and got.json()["name"] == "my_flow"
    assert json.loads(flow_file(home).read_text())["name"] == "Renamed"
    again = post(client, "/flows/my_flow/save", {"text": text, "version": version})
    assert (again.status_code, again.json()["code"]) == (409, "changed")
    assert post(client, "/flows/my_flow/save", {"text": text}).status_code == 400


def test_a_shipped_flow_is_only_saved_as_a_copy(client, home):
    source = agent_api.read_flow("noop_smoke")
    text = json.dumps(source["flow"])
    got = post(client, "/flows/noop_smoke/save", {"text": text, "version": source["version"]})
    assert (got.status_code, got.json()["code"]) == (403, "shipped")
    taken = post(client, "/flows/noop_smoke/save", {"text": text, "save_as": "my_flow"})
    assert taken.status_code == 409 and "already exists" in taken.json()["error"]
    assert post(client, "/flows/noop_smoke/save", {"text": text, "save_as": "../x"}).status_code == 400
    made = post(client, "/flows/noop_smoke/save", {"text": text, "save_as": "noop_mine"})
    assert made.json() == {"saved": True, "name": "noop_mine",
                           "shown": str(Path("domains/noop/workflows/noop_mine.json"))}
    assert flow_file(home, "noop_mine").is_file()
    assert agent_api.read_flow("noop_smoke")["version"] == source["version"]


def test_a_flow_removed_meanwhile_can_still_be_saved_as_a_new_one(client, home):
    version = agent_api.read_flow("my_flow")["version"]
    flow_file(home).unlink()
    text = json.dumps(FLOW)
    assert post(client, "/flows/my_flow/save", {"text": text, "version": version}).status_code == 409
    assert post(client, "/flows/my_flow/save", {"text": text, "save_as": "kept"}).json()["saved"]


def test_an_invalid_flow_is_not_saved(client, home):
    before = flow_file(home).read_bytes()
    version = agent_api.read_flow("my_flow")["version"]
    for text in ("{", json.dumps({"steps": [{"action": "nope", "description": "d"}]})):
        got = post(client, "/flows/my_flow/save", {"text": text, "version": version})
        assert got.status_code == 400 and not got.json()["saved"]
    assert flow_file(home).read_bytes() == before


@pytest.mark.parametrize("url", ["/flows/check", "/flows/change", "/flows/my_flow/save"])
def test_the_editor_routes_refuse_other_sites_and_unusable_bodies(client, url):
    body = {"text": "{}"}
    assert client.post(url, json=body, headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.post(url, json=body).status_code == 403
    assert client.post(url, content=b"\xff", headers={"Origin": ORIGIN}).status_code == 400
    assert post(client, url, {"text": 3}).status_code == 400
    assert post(client, url, {"text": "x" * MAX_FLOW_BYTES}).status_code == 400
    client.cookies.clear()
    assert post(client, url, body).status_code == 403


def test_the_edit_page_names_the_schedules_that_run_the_flow(client, monkeypatch):
    monkeypatch.setattr(agent_api, "list_schedules", lambda **_: {"schedules": [
        {"id": "aaaaaaaa", "label": "Nightly", "flows": ["my_flow"]},
        {"id": "bbbbbbbb", "flows": ["other"]}]})
    page = client.get("/flows/my_flow/edit").text
    assert "Nightly" in page and "bbbbbbbb" not in page


# ── one change to a flow ──────────────────────────────────────────────────────

ECHO = {"action": "noop_echo", "description": "read", "extra": {"key": "n"}}
NESTED = {"steps": [
    FLOW["steps"][0],
    {"action": "for_each_item", "description": "loop", "extra": {"steps": [
        {"action": "parallel", "description": "both", "extra": {"steps": [
            {"action": "wait", "description": "w", "wait_for": "#a"}]}}]}},
    {"action": "for_each_item", "description": "flat", "steps": []}]}


def described(steps):
    return [s["description"] for s in steps]


def test_insert_replace_and_remove_leave_the_input_alone():
    two = {"steps": [FLOW["steps"][0], {**ECHO, "description": "last"}]}
    before = json.dumps(two)
    assert described(agent_api.change_flow(two, "insert", "steps[1]", ECHO)["flow"]["steps"]) \
        == ["store", "read", "last"]
    assert described(agent_api.change_flow(two, "insert", "steps[2]", ECHO)["flow"]["steps"]) \
        == ["store", "last", "read"]
    assert described(agent_api.change_flow(two, "replace", "steps[0]", ECHO)["flow"]["steps"]) \
        == ["read", "last"]
    got = agent_api.change_flow(json.dumps(two), "remove", "steps[0]")
    assert described(got["flow"]["steps"]) == ["last"] and got["issues"] == []
    assert json.dumps(two) == before


def test_a_new_step_gets_its_domain_and_its_own_issues():
    flow = {"steps": [{"action": "nope", "description": "bad already"}]}
    got = agent_api.change_flow(flow, "insert", "steps[1]", {"action": "noop_echo", "description": "d"})
    assert got["flow"]["steps"][1]["domain"] == "noop"
    assert {i["path"] for i in got["issues"]} == {"steps[1].extra.key"}
    assert any(i["path"] == "steps[0].action" for i in got["errors"])


@pytest.mark.parametrize("path", ["steps[1].extra.steps[1]", "steps[1].extra.steps[0].extra.steps[0]",
                                  "steps[2].steps[0]"])
def test_a_path_reaches_nested_steps(path):
    got = agent_api.change_flow(NESTED, "insert", path, {"action": "wait", "description": "in", "wait_for": "#b"})
    assert got["ok"] and got["path"] == path
    assert json.dumps(got["flow"]).count('"in"') == 1
    assert agent_api.change_flow(got["flow"], "remove", path)["flow"] == NESTED


@pytest.mark.parametrize("path", [
    "steps[9]", "steps", "steps[-1]", "steps[0].extra.steps[0]", "steps[1].extra.other[0]",
    "steps[1].steps[0]", "steps[1].extra[0]", "extra.steps[0]", "variables[0]", "steps[0]x", "", None, 3])
def test_a_path_to_no_step_is_refused(path):
    assert agent_api.change_flow(NESTED, "insert", path, ECHO)["code"] == "bad_path"


def test_a_change_made_for_an_older_draft_is_refused():
    version = agent_api.draft_version(FLOW)
    assert agent_api.change_flow(FLOW, "insert", "steps[0]", ECHO, expected_version=version)["ok"]
    got = agent_api.change_flow({**FLOW, "name": "x"}, "remove", "steps[0]", expected_version=version)
    assert (got["ok"], got["code"]) == (False, "changed")


def test_unusable_changes_are_refused():
    assert agent_api.change_flow("{", "remove", "steps[0]")["code"] == "not_json"
    assert agent_api.change_flow("3", "remove", "steps[0]")["code"] == "not_a_flow"
    assert agent_api.change_flow(FLOW, "move", "steps[0]")["code"] == "bad_op"
    assert agent_api.change_flow(FLOW, "insert", "steps[0]")["code"] == "bad_step"


# ── the actions panel ─────────────────────────────────────────────────────────

def test_the_panel_lists_every_action_but_the_test_only_ones():
    from stepper.engine.catalog import build_catalog
    blocks = build_catalog()["blocks"]
    names = {a["name"] for a in panel_actions()}
    assert names == {n for n, b in blocks.items() if b["domain"] != "noop"}
    assert {a["name"] for a in panel_actions(["noop"])} == set(blocks)
    click = next(a for a in panel_actions() if a["name"] == "click")
    assert click["needs"] == ["element"] and click["group"] == "Browser"


def test_the_change_route_adds_a_step_or_says_which_field_is_wrong(client):
    text = json.dumps(FLOW)
    good = post(client, "/flows/change", {"text": text, "op": "insert", "index": 1, "step": ECHO}).json()
    assert good["applied"] and described(json.loads(good["text"])["steps"]) == ["store", "read"]
    bad = post(client, "/flows/change", {"text": text, "op": "insert", "index": 1,
                                         "step": {"action": "noop_echo", "description": "d"}}).json()
    assert not bad["applied"] and [i["field"] for i in bad["issues"]] == ["key"]
    gone = post(client, "/flows/change", {"text": text, "op": "remove", "index": 7}).json()
    assert not gone["applied"] and gone["error"]
    for index in ("1", True, None):
        assert post(client, "/flows/change",
                    {"text": text, "op": "remove", "index": index}).status_code == 400


def test_the_change_route_keeps_a_mask_as_it_is(client):
    text = json.dumps({"steps": [{**ECHO, "extra": {"key": "n"}}], "variables": {"password": f"{MASK} 1"}})
    got = post(client, "/flows/change", {"text": text, "op": "insert", "index": 0, "step": ECHO}).json()
    assert got["applied"] and f"{MASK} 1" in got["text"]
