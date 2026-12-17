import json
import secrets
from queue import Empty

import pytest


def require(condition, message):
    if not condition:
        pytest.fail(message, pytrace=False)


def check_fill(tmp_path, run_flow, local_page, *, selector, input_kind, readonly=False):
    url, input_events = local_page
    secret = secrets.token_hex(24)
    variables = {}
    options = ()
    value = secret
    if input_kind == "interpolated":
        value = "{{password}}"
        variables["password"] = secret
    if input_kind == "data-row":
        value = "{{password}}"
        rows = tmp_path / "rows.json"
        rows.write_text(json.dumps([{"password": secret}]), encoding="utf-8")
        options = ("--data", str(rows))
    proc = run_flow([
        {"action": "navigate", "description": "Open the local form", "url": url},
        {"action": "fill", "description": "Fill the local form control",
         "element": {"css": selector}, "input_value": value, "extra": {"strict": True}},
    ], variables=variables, options=options)

    reports = tmp_path / "reports"
    run_dirs = [flow.parent for flow in reports.glob("*/flow.json")]
    require(len(run_dirs) == 1, "Expected a single isolated run with flow.json")
    run_dir = run_dirs[0]
    sinks = {"stdout": proc.stdout, "stderr": proc.stderr}
    for name in ("logs/run.log", "flow.json", "results.json", "progress.jsonl"):
        path = run_dir / name
        require(path.is_file(), f"Missing enabled sink {name}")
        sinks[name] = path.read_text(encoding="utf-8")

    allure_files = sorted((reports / "allure-results").glob("*.json"))
    require(bool(allure_files), "Missing generated Allure JSON")
    for path in allure_files:
        sinks[f"Allure JSON {path.name}"] = path.read_text(encoding="utf-8")

    ci_path = tmp_path / "ci.json"
    require(ci_path.is_file(), "Missing persisted CI summary")
    ci = ci_path.read_text(encoding="utf-8")
    require(ci in proc.stdout, "Missing printed CI summary")
    sinks["printed CI summary"] = proc.stdout[proc.stdout.index(ci):][:len(ci)]
    sinks["persisted CI summary"] = ci

    try:
        fill = next(step for step in json.loads(sinks["results.json"])["steps"]
                    if step["action"] == "fill")
    except (ValueError, KeyError, TypeError, StopIteration):
        pytest.fail("Missing fill record in results.json", pytrace=False)
    require(fill.get("description") == "Fill the local form control",
            "Missing ordinary fill action description in results")
    require(selector in sinks["flow.json"], "Missing ordinary selector in workflow snapshot")
    require(isinstance(fill.get("confidence"), (int, float)), "Missing result confidence")
    run_log = sinks["logs/run.log"].lower()
    require("resolver" in run_log and "css" in run_log and "confidence" in run_log,
            "Missing resolver source or confidence in run log")
    passed = not readonly
    require(proc.returncode == (0 if passed else 1), "Unexpected browser fill exit status")
    expected_status = "passed" if passed else "failed"
    require(fill.get("status") == expected_status, "Missing expected fill status in results")
    if passed:
        try:
            echoed = input_events.get(timeout=5)
        except Empty:
            pytest.fail("Browser did not report a form input event", pytrace=False)
        require(echoed == secret.encode(), "Browser input event did not contain the original value")
    else:
        error = (fill.get("error") or "").lower()
        require("readonly" in error and "not editable" in error,
                "Fill did not fail because the control was readonly")
        require(selector in error, "Readonly error lost the attempted locator")
        require(input_events.empty(), "Readonly control emitted an input event")

    contaminated = [label for label, content in sinks.items() if secret in content]
    require(not contaminated, "Synthetic form value escaped into " + ", ".join(contaminated))


# Private successful fill. A real browser fill writes the exact original
# synthetic value into a neutral-selector password control.
# Cover direct password selectors and neutral selectors across literal and interpolated inputs.
# Complete sink coverage. For successful and failed runs, assert enabled sinks exist.
@pytest.mark.parametrize("selector", ["input[type=password]#entry", "#entry"],
                         ids=["direct-password", "neutral"])
@pytest.mark.parametrize("input_kind", ["literal", "interpolated", "data-row"])
def test_private_successful_fill_and_complete_sink_coverage(
    tmp_path, run_flow, local_page, selector, input_kind,
):
    check_fill(tmp_path, run_flow, local_page, selector=selector, input_kind=input_kind)


# Private failed fill. A real readonly control rejects the attempted fill.
# Complete sink coverage. For successful and failed runs, assert enabled sinks exist.
def test_private_failed_fill_and_complete_sink_coverage(tmp_path, run_flow, local_page):
    check_fill(tmp_path, run_flow, local_page, selector="#locked", input_kind="literal", readonly=True)
