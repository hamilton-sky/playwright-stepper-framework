"""`stepper run` refuses a malformed workflow with one line, not a traceback."""
import json
import os
import subprocess  # nosec B404 - the test starts child processes with argv lists
import sys

from stepper.bootstrap import project


def test_a_malformed_guard_is_a_one_line_refusal_and_runs_nothing(tmp_path):
    folder, _ = project.init_project(tmp_path / "proj")
    flow = tmp_path / "bad_guard.json"
    flow.write_text(json.dumps({"name": "bad_guard", "steps": [
        {"action": "noop_set", "description": "set", "extra": {"key": "a", "value": 1}},
        {"action": "noop_echo", "description": "guarded", "when": {"all": 123},
         "extra": {"message": "never"}},
    ]}), encoding="utf-8")
    env = dict(os.environ, STEPPER_HOME=str(folder), PYTHONIOENCODING="utf-8")
    done = subprocess.run(  # nosec B603 - sys.executable or a fixed tool, fixed argv, no shell
        [sys.executable, "-m", "stepper", "run", str(flow), "--ci",
         "--ci-output", str(tmp_path / "ci.json")],
        cwd=folder, env=env, capture_output=True, text=True, timeout=60, check=False)

    assert done.returncode == 1
    assert "Traceback" not in done.stderr
    assert "error:" in done.stderr and "when.all must be a list" in done.stderr
    assert not (tmp_path / "ci.json").exists()
    assert not [p for p in (folder / "reports").glob("*_bad_guard_*")]
