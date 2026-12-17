import json
import sqlite3
from uuid import uuid4

import pytest


@pytest.fixture
def marker_write(tmp_path):
    database = tmp_path / "case.sqlite"
    marker = uuid4().hex
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE markers (id TEXT PRIMARY KEY)")

    def was_written():
        with sqlite3.connect(database) as connection:
            return connection.execute(
                "SELECT 1 FROM markers WHERE id = ?", (marker,),
            ).fetchone() is not None

    return {
        "action": "db_execute", "description": "Guarded marker write",
        "extra": {"sql": "INSERT INTO markers VALUES (?)", "params": [marker]},
    }, was_written


TEXT_QUERY = {
    "action": "db_query", "description": "Store a text value",
    "extra": {"sql": "SELECT 'not numeric'", "store_as": "typed_value"},
}
FAILING_GUARD = {"context_greater_than": {"key": "typed_value", "value": 1}}


def loop_steps(tmp_path, child):
    items = tmp_path / "items.json"
    items.write_text('[{"name":"one local item"}]', encoding="utf-8")
    return [
        {"action": "load_test_data", "description": "Load a local item",
         "extra": {"path": str(items)}},
        {"action": "for_each_item", "description": "Run guarded item steps",
         "extra": {"steps": [child]}},
    ]


def result_for(tmp_path, action):
    summary = json.loads((tmp_path / "ci.json").read_text(encoding="utf-8"))
    return next(step for step in summary["steps"] if step["action"] == action)


# Malformed top-level guard. Raw when: false is malformed. It fails before the
# guarded action executes, exits 1, and gives a reason identifying the guard and invalid type.
# Interfaces: an explicit null in raw workflow JSON is malformed.
@pytest.mark.parametrize("condition", [False, None], ids=["boolean", "null"])
def test_malformed_top_level_guard(run_flow, marker_write, condition):
    child, was_written = marker_write
    proc = run_flow([{**child, "when": condition}])
    assert not was_written(), "malformed root guard dispatched a marker write"
    assert proc.returncode == 1
    diagnostic = (proc.stdout + proc.stderr).lower()
    assert "guard" in diagnostic or "when" in diagnostic
    assert any(word in diagnostic for word in ("type", "object", "mapping", "dict"))


# A malformed child/combinator in a nested step, including a bad not operand
# hidden behind a valid true branch of any, also exits 1 with actionable diagnosis and no guarded write.
@pytest.mark.parametrize("condition", [
    False,
    {"any": [{"context_equals": {"key": "typed_value", "value": "not numeric"}}, {"not": False}]},
], ids=["boolean-child", "hidden-invalid-not"])
def test_malformed_nested_guard(run_flow, tmp_path, marker_write, condition):
    child, was_written = marker_write
    proc = run_flow([TEXT_QUERY, *loop_steps(tmp_path, {**child, "when": condition})])
    assert not was_written(), "malformed nested guard dispatched a marker write"
    assert proc.returncode == 1
    diagnostic = (proc.stdout + proc.stderr).lower()
    assert "guard" in diagnostic or "when" in diagnostic
    assert any(word in diagnostic for word in ("type", "object", "mapping", "dict"))


# Failed sequential guard. In both for_each_item and ensure_login a child evaluator
# failure prevents its call and fails the parent and yields CLI exit 1.
@pytest.mark.parametrize("parent", ["for_each_item", "ensure_login"])
def test_failed_sequential_guard(run_flow, tmp_path, local_page, marker_write, parent):
    child, was_written = marker_write
    child["when"] = FAILING_GUARD
    url, _ = local_page
    if parent == "for_each_item":
        steps = loop_steps(tmp_path, child)
    else:
        steps = [{"action": parent, "description": "Check local login",
                  "extra": {"check_url": url, "login_steps": [child]}}]
    proc = run_flow([TEXT_QUERY, *steps])
    assert result_for(tmp_path, "db_query")["status"] == "passed"
    assert not was_written(), f"evaluator failure dispatched a marker write in {parent}"
    assert result_for(tmp_path, parent)["status"] == "failed"
    assert proc.returncode == 1


# Parallel child guards. In tabs and isolated_browser, a valid false guard makes
# zero child calls and leaves a parent with no other failures passed, with CLI exit 0.
# A failed guard makes zero calls, fails the child and parent, and yields CLI exit 1.
@pytest.mark.parametrize("mode", ["tabs", "isolated_browser"])
@pytest.mark.parametrize("failing", [False, True], ids=["false", "evaluation-error"])
def test_parallel_child_guards(run_flow, tmp_path, mode, failing):
    name = f"guarded-{uuid4().hex}.png"
    condition = FAILING_GUARD if failing else {
        "context_equals": {"key": "typed_value", "value": "different text"},
    }
    proc = run_flow([TEXT_QUERY, {
        "action": "parallel", "description": "Run guarded parallel steps",
        "extra": {"mode": mode, "steps": [{
            "action": "web_screenshot", "description": "Guarded screenshot",
            "extra": {"name": name}, "when": condition,
        }]},
    }])
    parent = result_for(tmp_path, "parallel")
    assert result_for(tmp_path, "db_query")["status"] == "passed"
    assert not any(tmp_path.rglob(name)), f"{mode} dispatched the guarded screenshot"
    assert parent["status"] == ("failed" if failing else "passed")
    assert proc.returncode == (1 if failing else 0)
    if failing:
        reason = (parent["error"] or "").lower()
        assert any(word in reason for word in ("numeric", "type", "number", "context_greater_than"))
