"""Story 1: Live steps survive an unfinished run."""
from __future__ import annotations

import json

import pytest

from stepper import agent_api
from stepper.engine.interfaces import StepConfig, StepResult
from stepper.engine.reporter.run_report_reporter import RunReportReporter

import ui_support as S


def _result(status="passed", n=1, **kw):
    return StepResult(step=StepConfig(action="click", description=f"step {n}"),
                      status=status, **kw)


def _reporter(tmp_path, name="flow"):
    return RunReportReporter(reports_base=str(tmp_path / "reports"), test_name=name)


def _lines(reporter):
    path = reporter.manager.current_test_dir / "progress.jsonl"
    assert path.is_file(), "progress.jsonl is not in the run folder"
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


# While a run is going, each finished top-level step adds one JSON line to
# reports/<run_id>/progress.jsonl, with the same keys as that step's row in results.json
def test_each_finished_step_adds_one_line_while_the_run_is_going(tmp_path):
    rep = _reporter(tmp_path)
    rep.start_suite("flow.json")
    rep.record_step(_result("passed", 1))
    assert [r["num"] for r in _lines(rep)] == [1]
    rep.record_step(_result("failed", 2, error="boom"))
    rows = _lines(rep)
    assert [r["num"] for r in rows] == [1, 2]
    assert rows[1]["status"] == "failed" and rows[1]["error"] == "boom"
    assert not (rep.manager.current_test_dir / "results.json").exists(), "run still going"


def test_a_progress_line_has_the_keys_of_the_results_row(tmp_path):
    rep = _reporter(tmp_path)
    rep.start_suite("flow.json")
    rep.record_step(_result("passed", 1, screenshots=["/x/shots/a.png"], duration_ms=7.0))
    rep.record_step(_result("skipped", 2, skip_reason="when was false"))
    progress = _lines(rep)
    rep.finish_suite()
    results = json.loads((rep.manager.current_test_dir / "results.json").read_text())["steps"]
    assert len(progress) == len(results) == 2
    for line, row in zip(progress, results):
        assert set(line) == set(row)
        for key in ("num", "description", "action", "status", "duration_ms",
                    "screenshots", "error", "skip_reason"):
            assert line[key] == row[key], key


# agent_api.read_run(run_id) on a run folder with progress.jsonl and no results.json
# returns those steps, with status incomplete and the step counts taken from them;
# a truncated last line is ignored, not an error.
def _unfinished(tmp_path, monkeypatch, lines, tail=""):
    proj = S.make_project(tmp_path, monkeypatch)
    run = S.write_run(proj, "db_smoke", steps=[], finished=False)
    (run / "progress.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines) + tail)
    return run


def test_read_run_reads_the_steps_of_an_unfinished_run(tmp_path, monkeypatch):
    run = _unfinished(tmp_path, monkeypatch, [S.step_row(1), S.step_row(2, "failed", error="x")])
    got = agent_api.read_run(run.name)
    assert got["status"] == "incomplete"
    assert [s["num"] for s in got["steps"]] == [1, 2]
    assert (got["total_steps"], got["passed"], got["failed"]) == (2, 1, 1)


def test_a_truncated_last_line_is_ignored_not_an_error(tmp_path, monkeypatch):
    run = _unfinished(tmp_path, monkeypatch, [S.step_row(1)], tail='{"num": 2, "descr')
    got = agent_api.read_run(run.name)
    assert "error" not in got
    assert got["status"] == "incomplete"
    assert [s["num"] for s in got["steps"]] == [1] and got["total_steps"] == 1


# agent_api.list_runs() counts the same steps for such a run.
def test_list_runs_counts_the_steps_of_an_unfinished_run(tmp_path, monkeypatch):
    _unfinished(tmp_path, monkeypatch,
                [S.step_row(1), S.step_row(2, "failed"), S.step_row(3, "skipped")])
    row = agent_api.list_runs()["runs"][0]
    assert row["status"] == "incomplete"
    assert (row["total_steps"], row["passed"], row["failed"], row["skipped"]) == (3, 1, 1, 1)


# A finished run's read_run answer is unchanged (it still reads results.json).
def test_a_finished_run_still_reads_results_json(tmp_path):
    rep = _reporter(tmp_path, "db_smoke")
    rep.start_suite("db_smoke.json")
    rep.record_step(_result("passed", 1))
    rep.record_step(_result("passed", 2))
    rep.finish_suite()
    run_dir = rep.manager.current_test_dir
    assert len(_lines(rep)) == 2, "progress.jsonl is written during the run"
    # a stray extra line must not change what a finished run answers
    with open(run_dir / "progress.jsonl", "a") as f:
        f.write(json.dumps(S.step_row(3)) + "\n")
    got = agent_api.read_run(run_dir.name, stepper_root=tmp_path)
    assert got["status"] == "passed"
    assert [s["num"] for s in got["steps"]] == [1, 2] and got["total_steps"] == 2


# A run refused before its first step still leaves no run folder, even when launch.json
# was written; a folder holding anything besides launch.json is never removed.
def test_a_refused_run_leaves_no_folder_even_with_launch_json(tmp_path, monkeypatch):
    tag = S.new_secret()
    monkeypatch.setenv("STEPPER_RUN_TAG", tag)
    rep = _reporter(tmp_path)
    folder = rep.open()
    launch = json.loads((folder / "launch.json").read_text())
    assert launch == {"tag": tag}
    rep.discard()
    assert not folder.exists()


@pytest.mark.parametrize("extra", ["progress.jsonl", "screenshots/shot.png", "logs/run.log"])
def test_discard_never_removes_a_folder_holding_more_than_launch_json(tmp_path, monkeypatch, extra):
    monkeypatch.setenv("STEPPER_RUN_TAG", S.new_secret())
    rep = _reporter(tmp_path)
    folder = rep.open()
    assert (folder / "launch.json").is_file(), "launch.json is written when the tag is set"
    target = folder / extra
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x")
    rep.discard()
    assert folder.is_dir() and target.is_file()


# Interfaces: launch.json is written only for 32 lowercase hex characters.
@pytest.mark.parametrize("bad", ["abc", "G" * 32, "A" * 32, "a" * 31, "a" * 33])
def test_a_tag_that_is_not_32_lowercase_hex_is_ignored(tmp_path, monkeypatch, bad):
    good = S.new_secret()
    monkeypatch.setenv("STEPPER_RUN_TAG", good)
    assert (_reporter(tmp_path, "good").open() / "launch.json").is_file()
    monkeypatch.setenv("STEPPER_RUN_TAG", bad)
    assert not (_reporter(tmp_path, "bad").open() / "launch.json").exists()
