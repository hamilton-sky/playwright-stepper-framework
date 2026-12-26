"""
The agent tools that read what exists and run it: list_flows, read_flow,
run_flow, list_runs, read_run, screenshot — and the report-folder fixes they
depend on.

Before these, an agent could build and save a flow over MCP but not run it, and
nothing read a run's report back. The report folder could not have answered
anyway: it was created after the actions were given their screenshots folder
and after run.log was opened, so screenshots went to the site's artifacts
folder and run.log was never written.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from stepper import agent_api
from stepper.engine.reporter.run_report_manager import RunReportManager
from stepper.engine.reporter.run_report_reporter import RunReportReporter

RUN_ID = "2026-12-14_15-28-03_sd_happy_path_001"


def _fake_run(root: Path, run_id: str = RUN_ID, *, failed: bool = True) -> Path:
    run = root / "reports" / run_id
    (run / "screenshots").mkdir(parents=True)
    (run / "logs").mkdir()
    steps = [
        {"num": 1, "action": "sd_login", "description": "log in", "status": "passed",
         "duration_ms": 900, "screenshots": ["step_01_sd_login.png"], "error": ""},
        {"num": 2, "action": "sd_checkout", "description": "check out",
         "status": "failed" if failed else "passed", "duration_ms": 1100,
         "screenshots": ["step_02_sd_checkout.png"],
         "error": "sd_checkout: fill_postal_code() did not act" if failed else ""},
    ]
    (run / "results.json").write_text(json.dumps({"test_id": run_id, "steps": steps}))
    (run / "summary.json").write_text(json.dumps({
        "suite": "sd_happy_path", "started_at": "2026-12-14T15:28:03",
        "total_steps": 2, "passed": 2 - failed, "failed": int(failed), "skipped": 0,
        "total_duration_ms": 2000}))
    for s in steps:
        (run / "screenshots" / s["screenshots"][0]).write_bytes(b"\x89PNG fake")
    (run / "screenshots" / "extra.png").write_bytes(b"\x89PNG fake")
    (run / "logs" / "run.log").write_text("\n".join(f"line {i}" for i in range(100)))
    return run


# ── list_runs / read_run ──────────────────────────────────────────────────────

def test_list_runs_reads_each_folder_newest_first(tmp_path):
    _fake_run(tmp_path)
    _fake_run(tmp_path, "2026-12-14_16-00-00_sd_happy_path_001", failed=False)
    (tmp_path / "reports" / "allure-results").mkdir()          # not a run

    runs = agent_api.list_runs(stepper_root=tmp_path)["runs"]
    assert [r["run_id"] for r in runs] == ["2026-12-14_16-00-00_sd_happy_path_001", RUN_ID]
    assert [r["status"] for r in runs] == ["passed", "failed"]
    assert runs[1]["flow"] == "sd_happy_path" and runs[1]["screenshot_count"] == 3


def test_list_runs_filters_by_flow_and_status(tmp_path):
    _fake_run(tmp_path)
    _fake_run(tmp_path, "2026-12-14_16-00-00_db_smoke_001", failed=False)
    assert [r["flow"] for r in agent_api.list_runs("db_smoke", stepper_root=tmp_path)["runs"]] \
        == ["db_smoke"]
    assert [r["run_id"] for r in agent_api.list_runs(status="failed",
                                                     stepper_root=tmp_path)["runs"]] == [RUN_ID]


def test_a_folder_with_no_summary_is_incomplete_not_passed(tmp_path):
    (tmp_path / "reports" / "2026-12-14_15-00-00_db_smoke_001").mkdir(parents=True)
    assert agent_api.list_runs(stepper_root=tmp_path)["runs"][0]["status"] == "incomplete"


# ── missing evidence never reads as passed ───────────────────────────────────

def _evidence(root: Path, statuses, *, planned=None, **summary) -> Path:
    """A finished run with one row per status, and a flow.json of `planned` steps."""
    run = root / "reports" / RUN_ID
    run.mkdir(parents=True)
    rows = [{"num": n, "action": "noop_echo", "description": f"step {n}", "status": status}
            for n, status in enumerate(statuses, 1)]
    (run / "results.json").write_text(json.dumps({"steps": rows}))
    (run / "summary.json").write_text(json.dumps(
        {"failed": statuses.count("failed"), "total_steps": len(rows), **summary}))
    if planned is not None:
        (run / "flow.json").write_text(json.dumps(
            {"name": "sd_happy_path", "steps": [{"action": "noop_echo"}] * planned}))
    return run


def _statuses(root: Path) -> set:
    """The run's status, as read_run and list_runs each say it."""
    return {agent_api.read_run(RUN_ID, stepper_root=root)["status"],
            agent_api.list_runs(stepper_root=root)["runs"][0]["status"]}


def test_fewer_rows_than_the_summary_counts_is_incomplete(tmp_path):
    _evidence(tmp_path, ["passed"], total_steps=2)
    assert _statuses(tmp_path) == {"incomplete"}


def test_fewer_rows_than_planned_steps_is_incomplete(tmp_path):
    """The summary agrees with the rows: it only counts the steps that were recorded."""
    _evidence(tmp_path, ["passed", "healed"], planned=4)
    assert _statuses(tmp_path) == {"incomplete"}


def test_unreadable_results_are_incomplete(tmp_path):
    run = _evidence(tmp_path, ["passed", "passed"], planned=2)
    (run / "results.json").write_text('{"steps": [{"num": 1, "sta')
    assert _statuses(tmp_path) == {"incomplete"}


@pytest.mark.parametrize("statuses, planned, expected", [
    (["passed", "passed"], 2, "passed"),
    (["passed", "failed"], 2, "failed"),
    (["passed", "failed"], 5, "failed"),              # stopped at the failed step
    (["passed", "skipped"], 2, "passed"),             # its `when` was false
    (["passed", "healed"], 2, "healed"),
    (["passed", "passed", "passed"], 2, "passed"),    # a sub-workflow records its own rows
    (["passed", "passed"], None, "passed"),           # from before runs saved flow.json
])
def test_complete_evidence_reads_as_before(tmp_path, statuses, planned, expected):
    _evidence(tmp_path, statuses, planned=planned)
    assert _statuses(tmp_path) == {expected}


def test_a_summary_without_a_total_reads_as_before(tmp_path):
    _evidence(tmp_path, ["passed"], total_steps=None)
    assert _statuses(tmp_path) == {"passed"}


def test_read_run_puts_the_failure_first_with_its_screenshot(tmp_path):
    run = _fake_run(tmp_path)
    got = agent_api.read_run(RUN_ID, log_lines=5, stepper_root=tmp_path)

    assert got["status"] == "failed"
    assert got["failures"] == [{
        "num": 2, "action": "sd_checkout", "description": "check out", "status": "failed",
        "duration_ms": 1100, "error": "sd_checkout: fill_postal_code() did not act",
        "screenshots": ["step_02_sd_checkout.png"]}]
    shots = {s["name"]: s for s in got["screenshots"]}
    assert shots["step_02_sd_checkout.png"]["step"] == 2
    assert shots["extra.png"]["step"] is None                  # saved, named by no step
    assert Path(got["report_dir"]) == run
    assert got["log_tail"] == [f"line {i}" for i in range(95, 100)]
    assert "view_screenshot" in got["next"]


@pytest.mark.parametrize("bad", ["../etc", "nope", "2026-12-14_15-28-03_x/../y_001", ""])
def test_read_run_refuses_anything_but_a_run_folder_name(tmp_path, bad):
    assert "error" in agent_api.read_run(bad, stepper_root=tmp_path)


def test_screenshot_answers_a_path_and_refuses_a_traversal(tmp_path):
    _fake_run(tmp_path)
    found = agent_api.screenshot(RUN_ID, "step_01_sd_login.png", stepper_root=tmp_path)
    assert found["path"].endswith("step_01_sd_login.png") and found["bytes"] > 0
    assert "error" in agent_api.screenshot(RUN_ID, "../summary.json", stepper_root=tmp_path)
    missing = agent_api.screenshot(RUN_ID, "nope.png", stepper_root=tmp_path)
    assert "extra.png" in missing["screenshots"]


# ── list_flows / read_flow ────────────────────────────────────────────────────

def test_list_flows_names_every_shipped_workflow():
    from stepper.bootstrap import discovery
    root = Path(agent_api.__file__).parent
    shipped = {p.stem for p in discovery.workflow_files(root)}
    flows = agent_api.list_flows(check_ready=False)["flows"]
    assert {f["name"] for f in flows} == shipped
    assert all(f["valid"] for f in flows)


def test_list_flows_narrows_by_site_and_domain():
    names = {f["name"] for f in agent_api.list_flows("db", check_ready=False)["flows"]}
    assert "db_smoke" in names and "sd_happy_path" not in names
    http = agent_api.list_flows(domain="http", check_ready=False)["flows"]
    assert http and all("http" in f["domains"] for f in http)


def test_list_flows_says_whether_this_machine_can_run_each():
    flows = {f["name"]: f for f in agent_api.list_flows("noop")["flows"]}
    assert flows["noop_smoke"]["ready"] is True and "missing" not in flows["noop_smoke"]


def test_list_flows_names_each_missing_domain_once(monkeypatch):
    from stepper.bootstrap import pipeline as main
    monkeypatch.setattr(main, "preflight_domains",
                        lambda cfg, settings, domains: {"web": ["no browser"]}
                        if "web" in domains else {})
    got = agent_api.list_flows("sd")
    assert got["not_ready_here"] == {"web": ["no browser"]}
    assert all(f["ready"] is False and f["missing"] == ["web"] for f in got["flows"])


def test_read_flow_returns_the_json_and_its_issues():
    got = agent_api.read_flow("db_smoke")
    assert got["ok"] and got["component"] == "db"
    assert got["flow"]["steps"][0]["action"] == "db_execute"


def test_read_flow_suggests_a_close_name():
    assert "noop_smoke" in agent_api.read_flow("noop_smok")["did_you_mean"]


# ── run_flow ──────────────────────────────────────────────────────────────────

def test_run_flow_runs_and_answers_with_the_report():
    got = agent_api.run_flow("noop_smoke", timeout_s=120)
    assert got["ran"] and got["exit_code"] == 0 and got["status"] == "passed"
    assert got["flow"] == "noop_smoke" and got["total_steps"] == len(got["steps"]) == 3
    assert got["log_tail"], "run.log is written into the report folder"


@pytest.mark.parametrize("kwargs, words", [
    ({"name": "nope_nope"}, "no workflow"),
    ({"name": "noop_smoke", "env": {"PATH": "/tmp"}}, "may not set"),  # nosec B108 - a path string the test never creates
    ({"name": "noop_smoke", "env": {"LD_PRELOAD": "x"}}, "may not set"),
    ({"name": "noop_smoke", "variables": ["x"]}, "object"),
    ({"name": "noop_smoke", "heal": 9}, "heal"),
])
def test_run_flow_refuses_before_starting_anything(kwargs, words):
    got = agent_api.run_flow(**kwargs)
    assert got["ran"] is False and words in got["error"]


# ── the report folder ─────────────────────────────────────────────────────────

def test_two_runs_in_one_second_get_two_folders(tmp_path):
    first = RunReportManager(str(tmp_path)).create_test_report_dir("flow")
    second = RunReportManager(str(tmp_path)).create_test_report_dir("flow")
    assert first != second and first.is_dir() and second.is_dir()


def test_the_folder_exists_before_the_suite_starts_and_is_kept(tmp_path):
    reporter = RunReportReporter(reports_base=str(tmp_path), test_name="flow")
    opened = reporter.open()
    assert opened.is_dir() and reporter.open() == opened
    reporter.start_suite("flow.json")
    assert reporter.manager.current_test_dir == opened


def test_a_run_refused_before_it_started_leaves_no_folder(tmp_path):
    reporter = RunReportReporter(reports_base=str(tmp_path), test_name="flow")
    opened = reporter.open()
    reporter.discard()
    assert not opened.exists() and reporter.manager.current_test_dir is None


def test_screenshots_go_into_the_report_folder():
    from stepper.bootstrap.pipeline import RunConfig, resolve_screenshots_dir

    class Reporter:
        def __init__(self, base):
            self.inner = RunReportReporter(reports_base=str(base), test_name="x")
            self.manager = self.inner.manager

        def open(self):
            return self.inner.open()

    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        rep = Reporter(tmp)
        try:
            shots = resolve_screenshots_dir(RunConfig(workflow_path="x.json"), rep)
            assert shots == rep.manager.current_test_dir / "screenshots"
        finally:
            # The open report holds run.lock; Windows will not delete a file
            # that is still open, so release it before the folder goes.
            rep.inner.release()


def test_report_metadata_says_headless_when_the_run_was(tmp_path):
    from stepper.bootstrap.reporting import build_reporters
    _, test_reporter = build_reporters("x", "chromium", True, tmp_path)
    assert test_reporter._headless is True


# ── MCP ───────────────────────────────────────────────────────────────────────

def test_the_mcp_server_offers_the_run_tools():
    pytest.importorskip("mcp")
    import asyncio
    from stepper.mcp_server import build_server

    tools = {t.name: t for t in asyncio.run(build_server().list_tools())}
    assert {"list_flows", "read_flow", "run_flow", "list_runs", "read_run",
            "view_screenshot"} <= set(tools)
    for name in ("list_flows", "read_flow", "run_flow", "list_runs", "read_run"):
        schema = getattr(tools[name], "input_schema", None) or tools[name].inputSchema
        assert "stepper_root" not in json.dumps(schema), name


# ── the book has a chapter per tool ───────────────────────────────────────────

def test_every_tool_has_a_chapter_and_the_tools_chapter_names_them_all():
    from stepper.book import book, chapter_ids
    from stepper.mcp_server import TOOLS
    tools = book("tools")
    for name in TOOLS:
        assert f"`{name}`" in tools
        assert f"tool/{name}" in chapter_ids()
        page = book(name)
        assert page.startswith(f"# {name}") and "stepper_root" not in page


def test_a_tool_chapter_lists_its_arguments_and_next_step():
    from stepper.book import book
    page = book("tool/run_flow")
    assert "## Arguments" in page and "`env`" in page and "**Next:**" in page
