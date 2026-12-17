"""A passing final data row must not hide an earlier failure from CI."""
import json
from secrets import token_hex
from pathlib import Path

from stepper import cli
from stepper.bootstrap import pipeline


def test_ci_summary_includes_every_row_in_execution_order(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("STEPPER_HOME", str(tmp_path))
    monkeypatch.setenv("STEPPER_DB_PATH", str(tmp_path / "smoke.db"))
    source = Path(__file__).resolve().parents[2] / "domains/db/workflows/db_smoke.json"
    flow = json.loads(source.read_text(encoding="utf-8"))
    flow["steps"][3]["extra"]["expected"] = "{{expected_count}}"
    workflow = tmp_path / "flow.json"
    workflow.write_text(json.dumps(flow), encoding="utf-8")
    data = tmp_path / "rows.json"
    data.write_text('[{"expected_count": 2}, {"expected_count": 1}]', encoding="utf-8")
    output = tmp_path / "ci" / "summary.json"

    code = cli.run_cli(pipeline, [
        "run", str(workflow), "--data", str(data), "--ci", "--ci-output", str(output),
    ])
    stdout = capsys.readouterr().out

    assert code == 1
    first = ["passed"] * 3 + ["failed"]
    second = ["passed"] * 5 + ["skipped"]
    reports = sorted((tmp_path / "reports").glob("*/results.json"))
    assert [
        [s["status"] for s in json.loads(path.read_text(encoding="utf-8"))["steps"]]
        for path in reports
    ] == [first, second]

    summary = json.loads(output.read_text(encoding="utf-8"))
    assert summary["failed"] == 1
    assert summary["total_steps"] == 10
    assert summary["passed"] == 8
    assert summary["skipped"] == 1
    assert summary["healed"] == 0
    assert [step["status"] for step in summary["steps"]] == first + second
    assert summary["steps"][3]["error"]
    # ConsoleReporter also prints human-readable suite progress before the JSON.
    assert json.loads(stdout[stdout.index("{"):]) == summary


async def test_data_ci_ignores_shadow_comparison_that_finishes_during_close(tmp_path, monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    from stepper.engine.interfaces import ResolveResult
    from stepper.engine.resolvers.shadow_runner import DriftLog, DriftRecord, ShadowRunner
    from stepper.engine.session import NullSession

    monkeypatch.setenv("STEPPER_HOME", str(tmp_path))
    workflow = Path(__file__).resolve().parents[2] / "domains/noop/workflows/noop_smoke.json"
    output = tmp_path / "summary.json"
    cfg = pipeline.RunConfig(workflow_path=str(workflow), shadow=True, ci=True, ci_output=str(output))
    closed = asyncio.Event()

    async def collect(page, cfg):
        await closed.wait()
        raise RuntimeError("Page closed")

    drift_path = tmp_path / "drift.json"
    drift = DriftLog(drift_path)
    drift.append(DriftRecord("seed", "", "", "role", 1.0, [], 0.0))
    winner = ResolveResult(found=True, method="role", confidence=1.0)
    css = SimpleNamespace(priority=60, name="css", collect=collect)
    shadow = ShadowRunner(Mock(resolve=AsyncMock(return_value=winner)), [css], drift)
    monkeypatch.setattr(pipeline, "wrap_for_shadow", lambda cfg, resolver: shadow)

    async def close(self):
        closed.set()
        await asyncio.gather(*shadow._tasks)

    monkeypatch.setattr(NullSession, "close", close)
    await shadow.resolve(None, {"role": "button", "css": "#submit"})
    await pipeline.run_data_rows(cfg, [{}], {})

    assert drift.latest(1)[0]["drift_score"] == 1.0
    assert DriftLog(drift_path).latest(1)[0]["drift_score"] == 0.0
    assert json.loads(output.read_text(encoding="utf-8"))["drift_score"] == 0.0


async def test_data_ci_masks_runtime_values_after_row_cleanup(tmp_path, monkeypatch, capsys):
    from stepper.bootstrap import pipeline
    from stepper.engine.interfaces import StepConfig, StepResult
    from stepper.engine.reporter.redact import MASK, redact_text, register_form_value

    monkeypatch.setenv("STEPPER_HOME", str(tmp_path))
    workflow = tmp_path / "flow.json"
    workflow.write_text('{"steps": [{"action": "noop_set", "description": "Set proof", "extra": '
                        '{"key": "proof", "value": 1}}]}', encoding="utf-8")
    output = tmp_path / "ci.json"
    value = token_hex(18)
    raw_error = f"readonly at #entry, attempted {value}"
    result = StepResult(step=StepConfig(action="fill"), status="failed", error=raw_error)
    calls = 0

    async def execute(pipeline, *, data_row):
        nonlocal calls
        assert data_row
        calls += 1
        unchanged = redact_text(value) == value
        assert unchanged, "row inherited an earlier row's value"
        register_form_value(value)
        return [result], 0.0, None

    monkeypatch.setattr(pipeline, "_execute_pipeline", execute)
    cfg = pipeline.RunConfig(workflow_path=str(workflow), ci=True, ci_output=str(output))
    results = await pipeline.run_data_rows(cfg, [{}, {}], {})
    assert calls == 2
    assert len(results) == 2
    for recorded in results:
        assert recorded.status == "failed"
        unchanged = recorded.error == raw_error
        assert unchanged, "reporting changed the execution result"

    blob = output.read_text(encoding="utf-8")
    stdout = capsys.readouterr().out
    for label, report in (("CI file", blob), ("CI console", stdout)):
        exposed = value in report
        assert not exposed, label
        assert "readonly at #entry" in report
    summary = json.loads(blob)
    assert [step["status"] for step in summary["steps"]] == ["failed", "failed"]
    assert all(MASK in step["error"] for step in summary["steps"])


async def test_run_log_open_error_releases_report_and_sessions(tmp_path, monkeypatch):
    import logging
    from unittest.mock import AsyncMock

    import pytest

    from stepper.engine.reporter.run_lock import is_held

    monkeypatch.setenv("STEPPER_HOME", str(tmp_path))
    workflow = Path(__file__).resolve().parents[2] / "domains/noop/workflows/noop_smoke.json"
    real_prepare = pipeline.prepare_run
    real_handler = logging.FileHandler
    reporters = []
    close = AsyncMock(wraps=pipeline.close_run)
    monkeypatch.setattr(pipeline, "close_run", close)

    def prepare(*args, **kwargs):
        prepared = real_prepare(*args, **kwargs)
        reporters.append(prepared.test_reporter)
        return prepared

    def open_handler(path, *args, **kwargs):
        if Path(path).name == "run.log":
            raise OSError("run log unavailable")
        return real_handler(path, *args, **kwargs)

    monkeypatch.setattr(pipeline, "prepare_run", prepare)
    monkeypatch.setattr(logging, "FileHandler", open_handler)
    with pytest.raises(OSError, match="run log unavailable"):
        await pipeline.run(workflow_path=str(workflow))
    with pytest.raises(OSError, match="run log unavailable"):
        await pipeline.run_data_rows(pipeline.RunConfig(workflow_path=str(workflow)), [{}], {})

    assert close.await_count == 2
    for reporter in reporters:
        assert not is_held(reporter.manager.current_test_dir / "run.lock")
