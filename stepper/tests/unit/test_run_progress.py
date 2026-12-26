"""progress.jsonl, launch.json, the widened discard() rule, and read_run's fallback."""
import json
import os

import pytest

from stepper import agent_api
from stepper.engine.interfaces import StepConfig, StepResult
from stepper.engine.reporter.run_report_reporter import RunReportReporter

HEX32 = "0123456789abcdef" * 2
RUN_ID = "2026-12-14_15-28-03_sd_happy_path_001"


def _result(status="passed", description="do the thing", **kw) -> StepResult:
    return StepResult(step=StepConfig(action="click", description=description),
                      status=status, **kw)


@pytest.fixture
def reporter(tmp_path) -> RunReportReporter:
    return RunReportReporter(reports_base=str(tmp_path / "reports"), test_name="flow")


@pytest.fixture(autouse=True)
def _no_tag(monkeypatch):
    monkeypatch.delenv("STEPPER_RUN_TAG", raising=False)


# ── progress.jsonl ────────────────────────────────────────────────────────────

def test_progress_lines_equal_the_rows_results_json_gets(reporter):
    run = reporter.open()
    reporter.start_suite("flow.json")
    reporter.record_step(_result("passed", "first", duration_ms=12))
    reporter.record_step(_result("failed", "second é", error="boom"))
    lines = (run / "progress.jsonl").read_text(encoding="utf-8").splitlines()
    reporter.finish_suite()
    rows = json.loads((run / "results.json").read_text())["steps"]
    assert len(lines) == 2
    assert [json.loads(x) for x in lines] == rows


def test_record_step_before_a_run_folder_exists_writes_nothing(reporter):
    reporter.record_step(_result())
    assert reporter.manager.current_test_dir is None


def test_a_write_error_never_fails_the_run(reporter, monkeypatch):
    run = reporter.open()
    (run / "progress.jsonl").mkdir()          # opening it for append raises OSError
    reporter.record_step(_result())
    assert len(reporter._results) == 1


# ── launch.json ───────────────────────────────────────────────────────────────

def test_launch_json_written_for_a_32_hex_tag(reporter, monkeypatch):
    monkeypatch.setenv("STEPPER_RUN_TAG", HEX32)
    run = reporter.open()
    assert json.loads((run / "launch.json").read_text()) == {"tag": HEX32}


@pytest.mark.parametrize("value", ["../x", HEX32[:31], HEX32 + "a", HEX32.upper(), ""])
def test_launch_json_ignores_any_other_value(reporter, monkeypatch, value):
    monkeypatch.setenv("STEPPER_RUN_TAG", value)
    assert not (reporter.open() / "launch.json").exists()


def test_a_run_that_cannot_save_its_tag_stops_before_its_first_step(tmp_path, monkeypatch):
    """A real child: "the run did not start" may only be said when no step ran."""
    from stepper.bootstrap import project
    home, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(home))
    ran = tmp_path / "a_step_ran"
    patches = tmp_path / "patches"
    patches.mkdir()
    (patches / "sitecustomize.py").write_text(f"""
from pathlib import Path
write = Path.write_text
def write_text(self, *args, **kwargs):
    if self.name == "launch.json":
        raise OSError(28, "No space left on device")
    return write(self, *args, **kwargs)
Path.write_text = write_text

from stepper.engine.reporter.run_report_reporter import RunReportReporter
def record_step(self, result):
    write(Path({str(ran)!r}), "yes")
RunReportReporter.record_step = record_step
""", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(patches))

    got = agent_api.run_flow("noop_smoke", timeout_s=120)
    assert got["ran"] is False and got["exit_code"] == 1
    assert not ran.exists()
    assert "No space left on device" in "\n".join(got["output_tail"])
    assert agent_api.list_runs()["runs"] == []


# ── discard() ─────────────────────────────────────────────────────────────────

def test_discard_removes_a_folder_holding_only_launch_json(reporter, monkeypatch):
    monkeypatch.setenv("STEPPER_RUN_TAG", HEX32)
    run = reporter.open()
    assert (run / "launch.json").is_file()
    reporter.discard()
    assert not run.exists() and reporter.manager.current_test_dir is None


def _kept(reporter, monkeypatch, write):
    monkeypatch.setenv("STEPPER_RUN_TAG", HEX32)
    run = reporter.open()
    write(run)
    reporter.discard()
    assert run.is_dir() and reporter.manager.current_test_dir == run


def test_discard_keeps_a_progress_file(reporter, monkeypatch):
    _kept(reporter, monkeypatch, lambda r: (r / "progress.jsonl").write_text("{}\n"))


def test_discard_keeps_a_screenshot(reporter, monkeypatch):
    def write(run):
        (run / "screenshots").mkdir(exist_ok=True)
        (run / "screenshots" / "a.png").write_bytes(b"\x89PNG")
    _kept(reporter, monkeypatch, write)


def test_discard_keeps_a_run_log(reporter, monkeypatch):
    def write(run):
        (run / "logs").mkdir(exist_ok=True)
        (run / "logs" / "run.log").write_text("x")
    _kept(reporter, monkeypatch, write)


def test_discard_keeps_a_launch_json_in_a_subfolder(reporter, monkeypatch):
    def write(run):
        (run / "sub").mkdir()
        (run / "sub" / "launch.json").write_text("{}")
    _kept(reporter, monkeypatch, write)


def test_discard_keeps_a_symlinked_launch_json(reporter, tmp_path):
    run = reporter.open()
    target = tmp_path / "elsewhere.json"
    target.write_text("{}")
    os.symlink(target, run / "launch.json")
    reporter.discard()
    assert run.is_dir() and target.is_file()


def test_discard_keeps_any_folder_once_the_suite_started(reporter, monkeypatch):
    monkeypatch.setenv("STEPPER_RUN_TAG", HEX32)
    run = reporter.open()
    reporter.start_suite("flow.json")
    reporter.discard()
    assert run.is_dir()


# ── run.lock ──────────────────────────────────────────────────────────────────

def test_open_leaves_run_lock_held_and_release_frees_it(reporter):
    from stepper.engine.reporter import run_lock
    run = reporter.open()
    assert run_lock.is_held(run / "run.lock") is True
    reporter.release()
    assert run_lock.is_held(run / "run.lock") is False
    reporter.release()


def test_discard_removes_a_folder_holding_only_launch_json_and_run_lock(reporter, monkeypatch):
    monkeypatch.setenv("STEPPER_RUN_TAG", HEX32)
    run = reporter.open()
    assert (run / "launch.json").is_file() and (run / "run.lock").is_file()
    reporter.discard()
    assert not run.exists() and reporter.manager.current_test_dir is None


def test_discard_keeps_a_symlinked_run_lock(reporter, tmp_path):
    run = reporter.open()
    reporter.release()
    (run / "run.lock").unlink()
    target = tmp_path / "elsewhere.lock"
    target.write_text("")
    os.symlink(target, run / "run.lock")
    reporter.discard()
    assert run.is_dir() and target.is_file()


def test_a_lock_that_cannot_be_taken_does_not_fail_open(reporter, monkeypatch):
    from stepper.engine.reporter import run_lock

    def refuse(path):
        raise OSError("read-only")
    monkeypatch.setattr(run_lock, "hold", refuse)
    assert reporter.open().is_dir()
    reporter.release()


# ── read_run / list_runs fall back to progress.jsonl ──────────────────────────

def _unfinished(root):
    run = root / "reports" / RUN_ID
    run.mkdir(parents=True)
    rows = [{"num": 1, "action": "click", "description": "a", "status": "passed"},
            {"num": 2, "action": "click", "description": "b", "status": "failed",
             "error": "x"}]
    text = "".join(json.dumps(r) + "\n" for r in rows) + '{"num": 3, "acti'
    (run / "progress.jsonl").write_text(text, encoding="utf-8")
    return run


def test_read_run_uses_progress_when_results_are_missing(tmp_path):
    _unfinished(tmp_path)
    got = agent_api.read_run(RUN_ID, stepper_root=tmp_path)
    assert got["status"] == "incomplete" and got["total_steps"] == 2
    assert [s["num"] for s in got["steps"]] == [1, 2]


def test_list_runs_counts_the_same(tmp_path):
    _unfinished(tmp_path)
    row = agent_api.list_runs(stepper_root=tmp_path)["runs"][0]
    assert row["status"] == "incomplete" and row["total_steps"] == 2


def test_a_non_json_output_value_is_stringified_like_results_json(reporter):
    from pathlib import Path
    run = reporter.open()
    reporter.start_suite("flow.json")
    reporter.record_step(_result("passed", "odd", output={"p": Path("/x")}))
    line = (run / "progress.jsonl").read_text(encoding="utf-8").splitlines()[0]
    reporter.finish_suite()
    rows = json.loads((run / "results.json").read_text())["steps"]
    assert json.loads(line) == rows[0]
