import pytest

from stepper import agent_api
from stepper.bootstrap import project


def test_failed_replacement_preserves_saved_workflow(tmp_path, monkeypatch):
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    name = "save_integrity"
    flow = {"steps": [{"action": "noop_set", "description": "store",
                       "extra": {"key": "x", "value": 1}}]}
    assert agent_api.save_flow(flow, name)["saved"]
    path = home / "domains" / "noop" / "workflows" / f"{name}.json"
    original = path.read_bytes()
    assert original

    replacement = dict(flow, description="\ud800")
    assert agent_api.validate_flow(replacement)["ok"]
    with pytest.raises(UnicodeEncodeError):
        agent_api.save_flow(replacement, name, replace=True)
    assert path.read_bytes() == original
