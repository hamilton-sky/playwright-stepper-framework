"""Keep the local suite independent of live accounts and check the real run signature."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import create_autospec

import pytest
import yaml

from stepper.tests import test_workflow as workflows


def test_offline_browser_coverage_does_not_depend_on_live_credentials():
    path = Path(__file__).resolve().parents[3] / ".github/workflows/ci.yml"
    job = yaml.safe_load(path.read_text())["jobs"]["integration-tests"]
    steps = job["steps"]
    layouts = [s for s in steps if "test_layout_in_browser.py" in s.get("run", "")]
    assert len(layouts) == 1
    layout = layouts[0]
    assert not layout.get("if") and not layout.get("continue-on-error")
    assert "secrets." not in str([job.get("env"), layout.get("env")])
    assert steps.index(layout) < next(i for i, s in enumerate(steps) if s.get("id") == "creds")
    assert any("test_workflow.py" in s.get("run", "") and "creds" in s["if"] for s in steps)


@pytest.mark.parametrize("name", ["test_ol_smoke", "test_ol_search_and_add", "test_data_driven"])
async def test_integration_uses_the_public_pipeline(monkeypatch, name):
    run = create_autospec(workflows.run, return_value=[])
    monkeypatch.setattr(workflows, "run", run)
    monkeypatch.setenv("STEPPER_DISPOSABLE_OPENLIBRARY", "1")
    resolver = object()
    options = {"--headed": True, "--workflow": "ol_smoke_test.json"}
    request = SimpleNamespace(config=SimpleNamespace(getoption=options.__getitem__))
    kwargs = {"test_case": {"query": "book"}} if name == "test_data_driven" else {}
    await getattr(workflows, name)(stepper_resolver=resolver, request=request, **kwargs)
    run.assert_awaited_once()
    passed = run.await_args.kwargs
    assert Path(passed["workflow_path"]).is_file()
    assert passed["resolver"] is resolver and passed["headless"] is False
    if kwargs:
        assert passed["variables"] == kwargs["test_case"]


async def test_reading_list_changes_require_a_disposable_account(monkeypatch):
    run = create_autospec(workflows.run)
    monkeypatch.setattr(workflows, "run", run)
    monkeypatch.delenv("STEPPER_DISPOSABLE_OPENLIBRARY", raising=False)
    with pytest.raises(pytest.fail.Exception, match="disposable"):
        await workflows.test_ol_search_and_add(stepper_resolver=None, request=None)
    run.assert_not_called()


async def test_data_driven_workflows_also_require_a_disposable_account(monkeypatch):
    run = create_autospec(workflows.run, return_value=[])
    monkeypatch.setattr(workflows, "run", run)
    monkeypatch.delenv("STEPPER_DISPOSABLE_OPENLIBRARY", raising=False)
    options = {"--headed": False, "--workflow": "ol_search_and_add.json"}
    request = SimpleNamespace(config=SimpleNamespace(getoption=options.__getitem__))
    with pytest.raises(pytest.fail.Exception, match="disposable"):
        await workflows.test_data_driven(None, {}, request)
    run.assert_not_called()
