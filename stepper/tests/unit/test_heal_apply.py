"""
`heal apply <workflow>` reads that workflow's heal suggestions, and patches
only the steps they were made for.

Before: it took the newest heal_suggestions.json under reports/ from *any*
workflow, patched every step sharing a description even when its element
differed, and exited 0 when it found nothing.
"""
from __future__ import annotations

import json
import os
from pathlib import Path


from stepper.bootstrap import pipeline as main
from stepper.bootstrap.pipeline import _steps_for, apply_heals, find_heal_suggestions


def _write_run(reports: Path, name: str, suggestions: list, mtime: float) -> Path:
    run = reports / name
    run.mkdir(parents=True)
    path = run / "heal_suggestions.json"
    path.write_text(json.dumps(suggestions), encoding="utf-8")
    os.utime(path, (mtime, mtime))
    return path


def test_only_this_workflows_runs_are_read(tmp_path):
    reports = tmp_path / "reports"
    mine = _write_run(reports, "2026-12-01_09-00-00_sd_heal_test_001", [{"x": 1}], 1000)
    _write_run(reports, "2026-12-01_10-00-00_ol_smoke_test_001", [{"x": 2}], 2000)
    _write_run(reports, "2026-12-01_11-00-00_heal_test_001", [{"x": 3}], 3000)

    found = find_heal_suggestions(tmp_path / "wf" / "sd_heal_test.json", reports)

    assert found == mine


def test_a_shorter_name_does_not_match_a_longer_workflows_runs(tmp_path):
    reports = tmp_path / "reports"
    _write_run(reports, "2026-12-01_09-00-00_sd_heal_test_001", [{"x": 1}], 1000)

    assert find_heal_suggestions(tmp_path / "wf" / "heal_test.json", reports) is None


def test_the_newest_of_this_workflows_runs_wins(tmp_path):
    reports = tmp_path / "reports"
    _write_run(reports, "2026-12-01_09-00-00_wf_001", [{"x": 1}], 1000)
    newer = _write_run(reports, "2026-12-01_09-05-00_wf_001", [{"x": 2}], 2000)

    assert find_heal_suggestions(tmp_path / "wf.json", reports) == newer


def test_a_step_sharing_the_description_but_not_the_element_is_left_alone():
    healed_one = {"action": "click", "description": "Click Login", "element": {"css": "#old"}}
    other      = {"action": "click", "description": "Click Login", "element": {"css": "#fine"}}
    suggestion = {"action": "click", "description": "Click Login",
                  "original": {"css": "#old"}, "healed": {"css": "#new"}}

    assert _steps_for(suggestion, [healed_one, other]) == [healed_one]


def test_a_suggestion_without_action_or_original_still_matches_on_description():
    s = {"action": "click", "description": "Go", "element": {"css": "#a"}}
    assert _steps_for({"description": "Go"}, [s]) == [s]


def test_nothing_found_exits_1(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(main, "_stepper_root", tmp_path)
    workflow = tmp_path / "sites" / "x" / "workflows" / "wf.json"
    workflow.parent.mkdir(parents=True)
    workflow.write_text("[]", encoding="utf-8")

    assert apply_heals(workflow, auto_yes=True) == 1
    assert "no heal_suggestions.json from a run of wf" in capsys.readouterr().out


def test_applies_only_the_healed_step(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_stepper_root", tmp_path)
    workflow = tmp_path / "sites" / "x" / "workflows" / "wf.json"
    workflow.parent.mkdir(parents=True)
    workflow.write_text(json.dumps({"steps": [
        {"action": "click", "description": "Click Login", "element": {"css": "#old"}},
        {"action": "click", "description": "Click Login", "element": {"css": "#fine"}},
    ]}), encoding="utf-8")
    _write_run(tmp_path / "reports", "2026-12-01_09-00-00_wf_001", [
        {"action": "click", "description": "Click Login",
         "original": {"css": "#old"}, "healed": {"css": "#new"}},
    ], 1000)

    assert apply_heals(workflow, auto_yes=True) == 0

    steps = json.loads(workflow.read_text(encoding="utf-8"))["steps"]
    assert [s["element"] for s in steps] == [{"css": "#new"}, {"css": "#fine"}]
