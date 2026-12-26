"""
run_flow for a job runner: `stepper mcp --job`, inline flows, the domain
allowlist and the report bundle.

A queue worker (Jobatarium's, for one) starts the MCP server per job, calls
run_flow once, and decides from the answer whether the job succeeded, should
be retried, and which files to upload. Before job mode, a run that never
started came back as an ordinary answer — the job "succeeded" — and a job's
arguments could point the run anywhere through `env`.
"""
from __future__ import annotations

import asyncio
import json
import zipfile
from pathlib import Path

import pytest

from stepper import agent_api
from stepper.bootstrap import project

NOOP_FLOW = {"steps": [
    {"action": "noop_set", "description": "store a value", "extra": {"key": "x", "value": 1}},
    {"action": "noop_echo", "description": "say it", "extra": {"key": "x"}},
]}


@pytest.fixture
def tidy_reports(tmp_path, monkeypatch):
    """Give real child runs a private project owned by pytest."""
    folder, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(folder))
    return folder


# ── inline flows ──────────────────────────────────────────────────────────────

def test_an_inline_flow_runs_once_and_is_not_saved(tidy_reports):
    from stepper.bootstrap import discovery
    got = agent_api.run_flow("zz_job_inline", flow=NOOP_FLOW, timeout_s=120)
    assert got["ran"] and got["status"] == "passed" and got["flow"] == "zz_job_inline"
    assert not discovery.workflow_files(agent_api._STEPPER_ROOT, "zz_job_inline")
    report = Path(got["report_dir"])
    assert report == tidy_reports / "reports" / got["run_id"]
    assert (report / "results.json").is_file()


def test_an_inline_flow_with_errors_is_refused_with_its_issues():
    got = agent_api.run_flow("zz_job_bad", flow={"steps": [
        {"action": "noop_echo", "description": "x", "extra": {"message": "hi"}}]})
    assert got["ran"] is False and got["errors"][0]["code"] == "unknown_param"


@pytest.mark.parametrize("flow", ["{not json", NOOP_FLOW["steps"]])
def test_an_inline_flow_may_be_json_text_or_a_step_list(flow, tidy_reports):
    got = agent_api.run_flow("zz_job_inline", flow=flow, timeout_s=120)
    assert got["ran"] is (not isinstance(flow, str))
    if got["ran"]:
        report = Path(got["report_dir"])
        assert report == tidy_reports / "reports" / got["run_id"]
        assert (report / "results.json").is_file()


def test_an_inline_flow_needs_a_name_to_file_the_run_under():
    got = agent_api.run_flow("../evil", flow=NOOP_FLOW)
    assert got["ran"] is False and "lower_snake_case" in got["error"]


# ── the domain allowlist ──────────────────────────────────────────────────────

def test_a_saved_flow_outside_the_allowed_domains_is_refused():
    got = agent_api.run_flow("sd_happy_path", allow_domains=["noop", "http"])
    assert got["ran"] is False and "web" in got["error"] and got["domains"] == ["web"]


def test_an_inline_flow_outside_the_allowed_domains_is_refused():
    got = agent_api.run_flow("zz_job_inline", flow=NOOP_FLOW, allow_domains=["web"])
    assert got["ran"] is False and "noop" in got["error"]


# ── the bundle ────────────────────────────────────────────────────────────────

def test_the_bundle_zips_the_report_and_lists_each_screenshot(tmp_path):
    run = tmp_path / "run"
    (run / "screenshots").mkdir(parents=True)
    (run / "logs").mkdir()
    (run / "results.json").write_text("{}")
    (run / "logs" / "run.log").write_text("log")
    (run / "screenshots" / "cart.png").write_bytes(b"\x89PNG")

    files = agent_api._bundle(run)
    assert [f["name"] for f in files] == ["report.zip", "cart.png"]
    assert [f["content_type"] for f in files] == ["application/zip", "image/png"]
    assert all(Path(f["path"]).is_absolute() and f["bytes"] > 0 for f in files)
    names = zipfile.ZipFile(files[0]["path"]).namelist()
    assert set(names) == {"results.json", "logs/run.log", "screenshots/cart.png"}


def test_a_bundled_run_answers_with_its_artifacts(tidy_reports):
    got = agent_api.run_flow("zz_job_inline", flow=NOOP_FLOW, bundle=True, timeout_s=120)
    assert got["artifacts"][0]["name"] == "report.zip"
    assert Path(got["artifacts"][0]["path"]).parent == Path(got["report_dir"])
    assert Path(got["report_dir"]) == tidy_reports / "reports" / got["run_id"]
    assert zipfile.is_zipfile(got["artifacts"][0]["path"])


# ── job mode over MCP ─────────────────────────────────────────────────────────

def test_job_answer_fails_a_run_that_never_started_or_timed_out():
    from stepper.mcp_server import JobRefused, job_answer
    with pytest.raises(JobRefused, match="no workflow"):
        job_answer({"ran": False, "error": "no workflow named 'x'"})
    with pytest.raises(JobRefused, match="stopped after"):
        job_answer({"ran": True, "timed_out": True, "error": "stopped after 5s",
                    "run_id": "r"})


def test_job_answer_passes_a_run_with_failed_steps_and_names_each_step():
    from stepper.mcp_server import job_answer
    got = job_answer({"ran": True, "status": "failed", "steps": [
        {"num": 1, "action": "sd_login", "description": "log in", "status": "failed"},
        {"num": 2, "action": "noop_echo", "status": "passed"}]})
    assert got["status"] == "failed"
    assert [s["name"] for s in got["steps"]] == ["log in", "noop_echo"]


@pytest.mark.parametrize("report, words", [
    ({"status": "incomplete", "exit_code": 1}, "part of its report is missing"),
    ({"status": "incomplete", "exit_code": 0}, "part of its report is missing"),
    ({"status": "passed", "exit_code": 1}, "exited with code 1"),
    ({"status": "healed", "exit_code": -9}, "exited with code -9"),
])
def test_job_answer_fails_a_run_it_cannot_vouch_for(report, words):
    from stepper.mcp_server import JobRefused, job_answer
    with pytest.raises(JobRefused, match=words) as refused:
        job_answer({"ran": True, "run_id": "the-run", "steps": [], **report})
    assert "the-run" in str(refused.value)


def test_job_answer_passes_a_finished_run_whatever_its_steps_did():
    from stepper.mcp_server import job_answer
    for status, code in (("failed", 1), ("passed", 0), ("healed", 0)):
        report = {"ran": True, "status": status, "exit_code": code, "steps": []}
        assert job_answer(report)["status"] == status


def test_a_real_run_with_an_include_and_a_skipped_step_is_complete(tidy_reports, tmp_path):
    """The planned steps are counted after includes are expanded, and a skip leaves a row."""
    from stepper.mcp_server import job_answer
    part = tmp_path / "part.json"
    part.write_text(json.dumps({"name": "part", "steps": NOOP_FLOW["steps"]}))
    flow = {"name": "zz_job_inline", "steps": [
        {"include": str(part)},
        {"action": "noop_echo", "description": "never", "extra": {"key": "x"},
         "when": {"context_equals": {"key": "nobody_set_this", "value": 1}}},
    ]}
    got = job_answer(agent_api.run_flow("zz_job_inline", flow=flow, timeout_s=120))
    assert got["status"] == "passed" and got["skipped"] == 1
    assert len(got["flow_snapshot"]["steps"]) == got["total_steps"] == len(NOOP_FLOW["steps"]) + 1


def test_job_run_flow_refuses_env_from_the_caller():
    pytest.importorskip("mcp")
    from stepper.mcp_server import _tool_error, job_run_flow
    with pytest.raises(_tool_error(), match="worker's config"):
        asyncio.run(job_run_flow(["noop"])("noop_smoke", env={"SAUCEDEMO_BASE_URL": "x"}))


def test_job_run_flow_reports_a_refusal_as_a_tool_error_with_its_reason():
    pytest.importorskip("mcp")
    from stepper.mcp_server import _tool_error, job_run_flow
    with pytest.raises(_tool_error(), match="does not run the web domain"):
        asyncio.run(job_run_flow(["noop"])("sd_happy_path"))


def test_a_retried_job_gets_the_first_runs_answer(tidy_reports):
    pytest.importorskip("mcp")
    from stepper.mcp_server import job_run_flow
    run = job_run_flow(["noop"])
    first = asyncio.run(run("zz_job_inline", flow=NOOP_FLOW, request_id="job-0001"))
    again = asyncio.run(run("zz_job_inline", flow=NOOP_FLOW, request_id="job-0001"))
    assert again["repeated"] is True and again["run_id"] == first["run_id"]
    assert again["artifacts"][0]["name"] == "report.zip"
    assert len(agent_api.list_runs()["runs"]) == 1


@pytest.mark.parametrize("still_going, words", [
    (True, "still going"), (False, "did not finish")])
def test_a_retried_job_whose_run_has_no_answer_is_a_tool_error(tidy_reports, still_going, words):
    pytest.importorskip("mcp")
    from stepper.engine.reporter import run_lock
    from stepper.mcp_server import _tool_error, job_run_flow
    run = job_run_flow(["noop"])
    first = asyncio.run(run("zz_job_inline", flow=NOOP_FLOW, request_id="job-0001"))
    report = Path(first["report_dir"])
    (report / "finished.json").unlink()
    lock = run_lock.hold(report / "run.lock") if still_going else None
    try:
        with pytest.raises(_tool_error(), match=words) as refused:
            asyncio.run(run("zz_job_inline", flow=NOOP_FLOW, request_id="job-0001"))
    finally:
        run_lock.release(lock)
    assert first["run_id"] in str(refused.value)
    assert len(agent_api.list_runs()["runs"]) == 1


def test_read_run_takes_a_request_id_over_mcp(tidy_reports):
    from stepper import mcp_server
    got = agent_api.run_flow("zz_job_inline", flow=NOOP_FLOW, request_id="job-0001", timeout_s=120)
    assert mcp_server.read_run(request_id="job-0001")["run_id"] == got["run_id"]


def test_the_job_server_sends_the_report_as_structured_content():
    pytest.importorskip("mcp")
    from stepper.mcp_server import build_server
    tools = {t.name: t for t in asyncio.run(build_server(job=True).list_tools())}
    tool = tools["run_flow"]
    schema = json.dumps(getattr(tool, "input_schema", None) or tool.inputSchema)
    assert "flow" in schema and "stepper_root" not in schema and "allow_domains" not in schema
    assert (getattr(tool, "output_schema", None) or getattr(tool, "outputSchema", None))
    assert "Job mode" in tool.description


def test_job_mode_leaves_mac_out_by_default():
    from stepper.mcp_server import JOB_DOMAINS
    assert "mac" not in JOB_DOMAINS and "web" in JOB_DOMAINS


# ── the CLI ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("argv, words", [
    (["mcp", "--allow-domains", "web"], "only applies with --job"),
    (["mcp", "--job", "--allow-domains", "web,webb"], "no domain 'webb'"),
])
def test_the_cli_refuses_a_bad_allowlist(argv, words, capsys):
    from stepper import cli
    from stepper.bootstrap import pipeline
    code = cli.run_cli(pipeline, argv)
    assert code != 0
    out = capsys.readouterr()
    assert words in out.out + out.err


# ── --show and wait seconds (the first real jobs: a video that should play) ──

def test_show_comes_from_the_server_never_from_the_job(monkeypatch):
    pytest.importorskip("mcp")
    from stepper import mcp_server
    seen = {}

    def fake_run_flow(name, variables=None, **kw):
        seen.update(kw)
        return {"ran": True, "status": "passed", "steps": []}

    monkeypatch.setattr(agent_api, "run_flow", fake_run_flow)
    asyncio.run(mcp_server.job_run_flow(["web"], show=True)("x_flow"))
    assert seen["show"] is True
    asyncio.run(mcp_server.job_run_flow(["web"])("x_flow"))
    assert seen["show"] is False


def test_the_cli_refuses_show_without_job(capsys):
    from stepper import cli
    from stepper.bootstrap import pipeline
    assert cli.run_cli(pipeline, ["mcp", "--show"]) != 0
    out = capsys.readouterr()
    assert "only applies with --job" in out.out + out.err


def test_wait_seconds_sleeps_that_long_and_refuses_a_bad_value(monkeypatch):
    from stepper.engine.actions.basic import WaitAction
    from stepper.engine.interfaces import ExecutionContext, StepConfig

    slept = []

    async def fake_sleep(s):
        slept.append(s)

    monkeypatch.setattr("stepper.engine.actions.basic.asyncio.sleep", fake_sleep)
    run = lambda extra: asyncio.run(WaitAction().execute(            # noqa: E731
        None, StepConfig(action="wait", description="let it play", extra=extra),
        None, ExecutionContext()))
    assert run({"seconds": 30}).status == "passed" and slept == [30.0]
    assert run({"seconds": 0}).status == "failed"
    assert run({"seconds": "soon"}).status == "failed"


def test_validate_checks_wait_seconds():
    ok = agent_api.validate_flow({"steps": [
        {"action": "wait", "description": "let it play", "extra": {"seconds": 20}}]})
    bad = agent_api.validate_flow({"steps": [
        {"action": "wait", "description": "let it play", "extra": {"seconds": 9000}}]})
    assert ok["ok"] and not bad["ok"]
