"""The flow JSON view, the saved flow.json, and the run page's expandable steps."""
import json
import re
import secrets

import pytest
from starlette.testclient import TestClient

import stepper.bootstrap.project as project
from stepper import agent_api
from stepper.engine.interfaces import StepConfig, StepResult
from stepper.engine.reporter.redact import MASK, is_secret, masked
from stepper.engine.reporter.run_report_reporter import RunReportReporter, step_row, step_snapshot
from stepper.ui.app import create_app
from stepper.ui.jsonview import code_html, json_lines

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
RUN_ID = "2026-12-15_10-00-00_secret_flow_001"
OLD_ID = "2026-12-15_09-00-00_secret_flow_001"

FLOW = {
    "name": "Secret flow",
    "steps": [
        {"action": "noop_set", "description": "store a count", "extra": {"key": "n", "value": 3}},
        {"action": "noop_echo", "description": "Type the password <b>", "input_value": "hunter2",
         "extra": {"key": "n", "api_token": "tok-123"}},  # nosec B105 - a test value
        {"action": "noop_echo", "description": "read it back", "extra": {"key": "n"}},
    ],
}


# ── the secret rule ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("key", ["password", "db_password", "api_key", "apiKey_x", "token",
                                 "Authorization", "session_cookie", "client-secret"])
def test_secret_looking_keys_are_masked(key):
    assert is_secret(key, "x")


@pytest.mark.parametrize("key", ["passenger", "key", "description", "tokens_used"])
def test_ordinary_keys_are_not(key):
    assert not is_secret(key, "x")


def test_input_value_is_a_secret_only_on_a_password_step():
    assert is_secret("input_value", "s", {"description": "Type the password"})
    assert is_secret("input_value", "s", {"element": {"css": "#pwd"}})
    assert not is_secret("input_value", "s", {"description": "Type the user name"})


def test_a_variable_reference_and_a_non_string_are_never_masked():
    assert not is_secret("password", "{{ password }}")
    assert not is_secret("token", 42)


def test_masked_copies_and_leaves_the_input_alone():
    out = masked(FLOW)
    assert out["steps"][1]["input_value"] == MASK
    assert out["steps"][1]["extra"]["api_token"] == MASK
    assert FLOW["steps"][1]["input_value"] == "hunter2"


# ── json_lines / code_html ────────────────────────────────────────────────────

def test_lines_match_json_dumps_layout():
    flow = {"steps": [{"action": "a", "extra": {"k": [1, True, None]}}]}
    lines = json_lines(flow, steps_at=True)
    text = [re.sub(r"<[^>]+>", "", str(ln["html"])).replace("&#34;", '"') for ln in lines]
    assert text == json.dumps(flow, indent=2).split("\n")


def test_a_description_is_escaped():
    html = str(code_html(json_lines({"d": "<script>alert(1)</script>"}), label="x"))
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_steps_get_anchors_folds_and_ranges():
    lines = json_lines(FLOW, steps_at=True)
    starts = [i for i, ln in enumerate(lines) if ln.get("step")]
    assert [lines[i]["step"] for i in starts] == [1, 2, 3]
    assert all(lines[i].get("fold") for i in starts)
    html = str(code_html(lines, label="f", anchor_prefix="flow-step-"))
    assert 'id="flow-step-2"' in html
    assert html.count('data-step="2"') == lines[starts[1]]["fold"]["end"] - starts[1] + 1


def test_a_secret_is_masked_in_the_text_with_a_show_button():
    html = str(code_html(json_lines(FLOW, steps_at=True), label="f"))
    assert "hunter2" not in html and "tok-123" not in html
    assert html.count('class="reveal"') == 2
    assert 'data-path="[&#34;steps&#34;, 1, &#34;input_value&#34;]"' in html


def test_a_value_masked_on_disk_has_nothing_to_reveal():
    html = str(code_html(json_lines(masked(FLOW), steps_at=True), label="f"))
    assert 'class="reveal"' not in html
    assert MASK in html


# ── what a run saves ──────────────────────────────────────────────────────────

def test_step_snapshot_drops_defaults():
    snap = step_snapshot(StepConfig(action="click", description="go", element={"css": "#a"}))
    assert snap == {"action": "click", "description": "go", "element": {"css": "#a"}}


def test_step_row_records_the_healed_selector():
    r = StepResult(step=StepConfig(action="click"), status="healed",
                   healed_element={"original": {"css": ".x"}, "healed": {"text": "Go"},
                                   "annotated_screenshot": "shots/a.png"})
    assert step_row(1, r)["healed_element"] == {"original": {"css": ".x"}, "healed": {"text": "Go"}}
    assert "healed_element" not in step_row(1, StepResult(step=StepConfig(action="a"), status="passed"))


def test_save_flow_writes_a_masked_snapshot(tmp_path):
    rep = RunReportReporter(reports_base=str(tmp_path), test_name="secret_flow")
    run = rep.open()
    steps = [StepConfig(action="fill", description="Type the password", input_value="hunter2")]
    rep.save_flow("secret_flow", steps)
    rep.release()
    data = json.loads((run / "flow.json").read_text(encoding="utf-8"))
    assert data == {"name": "secret_flow", "steps": [
        {"action": "fill", "description": "Type the password", "input_value": MASK}]}


# ── the pages ─────────────────────────────────────────────────────────────────

def _run(home, run_id, steps, status_failed=False, snapshot=True):
    run = home / "reports" / run_id
    (run / "screenshots").mkdir(parents=True)
    (run / "logs").mkdir()
    (run / "results.json").write_text(json.dumps({"test_id": run_id, "steps": steps}))
    failed = sum(1 for s in steps if s["status"] == "failed")
    (run / "summary.json").write_text(json.dumps({
        "suite": "secret_flow", "started_at": "2026-12-15T10:00:00", "total_steps": len(steps),
        "passed": len(steps) - failed, "failed": failed, "skipped": 0, "total_duration_ms": 30}))
    for s in steps:
        for name in s.get("screenshots", []):
            (run / "screenshots" / name).write_bytes(b"\x89PNG fake")
    if snapshot:
        (run / "flow.json").write_text(json.dumps(masked(FLOW)))


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder = (tmp_path / "proj").resolve()
    project.init_project(folder)
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    flows = folder / "domains" / "noop" / "workflows"
    flows.mkdir(parents=True, exist_ok=True)
    (flows / "secret_flow.json").write_text(json.dumps(FLOW))
    _run(folder, RUN_ID, [
        {"num": 1, "action": "noop_set", "description": "store a count", "status": "passed",
         "duration_ms": 10, "screenshots": ["step_01.png"], "error": ""},
        {"num": 2, "action": "noop_echo", "description": "Type the password <b>",
         "status": "failed", "duration_ms": 20, "screenshots": [], "error": "boom\nmore",
         "healed_element": {"original": {"css": ".a"}, "healed": {"text": "A"}}},
    ])
    _run(folder, OLD_ID, [
        {"num": 1, "action": "noop_set", "description": "store a count", "status": "passed",
         "duration_ms": 10, "screenshots": [], "error": ""}], snapshot=False)
    return folder


@pytest.fixture
def client(home):
    token = secrets.token_urlsafe(32)
    c = TestClient(create_app(port=PORT, token=token), base_url=ORIGIN, follow_redirects=False)
    c.cookies.set("stepper_ui", token)
    return c


def test_read_run_returns_the_snapshot(home):
    got = agent_api.read_run(RUN_ID)
    assert got["flow_snapshot"]["steps"][1]["input_value"] == MASK
    assert got["steps"][1]["healed_element"]["healed"] == {"text": "A"}
    assert agent_api.read_run(OLD_ID)["flow_snapshot"] is None


def test_run_rows_open_and_link_to_their_screenshots(client):
    text = client.get(f"/runs/{RUN_ID}").text
    assert 'class="step-toggle" type="button" aria-expanded="true" aria-controls="step-1-detail"' in text
    assert 'id="step-2-detail"' in text
    assert re.search(r'class="shot-item[^"]*" data-step="1"', text)
    assert 'data-open-step="1"' in text
    assert "hunter2" not in text and "tok-123" not in text
    assert "Healed selector" in text
    assert "/static/steps.js" in text and 'id="flow-data"' in text


def test_a_failed_run_lists_the_steps_it_never_reached(client):
    text = client.get(f"/runs/{RUN_ID}").text
    assert 'id="step-3"' in text
    assert "is-not-run" in text
    assert "Not run" in text


def test_a_run_without_flow_json_shows_the_current_file_with_a_note(client):
    text = client.get(f"/runs/{OLD_ID}").text
    assert "no saved copy of its flow" in text
    assert "Step JSON" not in text


def test_flow_page_shows_the_json_masked(client):
    r = client.get("/flows/secret_flow")
    assert r.status_code == 200
    text = r.text
    assert 'id="flow-step-2"' in text
    assert "Type the password &lt;b&gt;" in text
    code = text[text.index('<pre class="code'):text.index("</pre>")]
    assert "hunter2" not in code and "tok-123" not in code
    assert 'class="reveal"' in code


def test_unknown_flow_is_404(client):
    assert client.get("/flows/no_such_flow").status_code == 404


def test_flows_list_links_to_the_flow_page(client):
    assert 'href="/flows/secret_flow"' in client.get("/flows").text
