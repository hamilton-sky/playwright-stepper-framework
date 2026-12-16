"""
What the run cards and the Reports banner read: list_runs paging, `since`,
`thumbnail`, and run_summary.
"""
from __future__ import annotations

import json

from stepper import agent_api


def _run(root, run_id, statuses, shots=None, *, finished=True):
    run = root / "reports" / run_id
    (run / "screenshots").mkdir(parents=True)
    steps = []
    for i, st in enumerate(statuses, 1):
        names = (shots or {}).get(i, [])
        for n in names:
            (run / "screenshots" / n).write_bytes(b"png")
        steps.append({"num": i, "action": "click", "description": f"s{i}", "status": st,
                      "screenshots": names})
    if finished:
        (run / "results.json").write_text(json.dumps({"steps": steps}), encoding="utf-8")
        (run / "summary.json").write_text(json.dumps({"total_duration_ms": 1000}), encoding="utf-8")
    return run


def test_offset_and_total_page_through_every_run(tmp_path):
    for i in range(5):
        _run(tmp_path, f"2026-12-1{i}_10-00-00_flow_a_001", ["passed"])
    got = agent_api.list_runs(limit=2, offset=2, stepper_root=tmp_path)
    assert got["total"] == 5
    assert [r["run_id"][:10] for r in got["runs"]] == ["2026-12-12", "2026-12-11"]


def test_since_keeps_runs_from_that_day_on(tmp_path):
    _run(tmp_path, "2026-12-01_10-00-00_flow_a_001", ["passed"])
    _run(tmp_path, "2026-12-09_10-00-00_flow_a_001", ["passed"])
    got = agent_api.list_runs(since="2026-12-08", stepper_root=tmp_path)
    assert got["total"] == 1 and got["runs"][0]["run_id"].startswith("2026-12-09")
    assert "error" in agent_api.list_runs(since="last week", stepper_root=tmp_path)


def test_a_failed_run_is_pictured_where_it_failed(tmp_path):
    _run(tmp_path, "2026-12-09_10-00-00_flow_a_001", ["passed", "failed", "skipped"],
         {1: ["one.png"], 2: ["err.png"]})
    _run(tmp_path, "2026-12-10_10-00-00_flow_a_001", ["passed", "passed"],
         {1: ["a.png"], 2: ["b.png"]})
    _run(tmp_path, "2026-12-11_10-00-00_flow_a_001", ["passed"])
    rows = {r["run_id"][:10]: r["thumbnail"] for r in agent_api.list_runs(stepper_root=tmp_path)["runs"]}
    assert rows["2026-12-09"] == {"name": "err.png", "step": 2}
    assert rows["2026-12-10"] == {"name": "b.png", "step": 2}
    assert rows["2026-12-11"] is None


def test_run_summary_counts_the_window_and_names_the_flows_failing_now(tmp_path):
    _run(tmp_path, "2026-12-01_10-00-00_old_001", ["failed"])            # before the window
    _run(tmp_path, "2026-12-09_10-00-00_flow_a_001", ["failed"])
    _run(tmp_path, "2026-12-10_10-00-00_flow_a_001", ["passed"])          # flow_a recovered
    _run(tmp_path, "2026-12-10_11-00-00_flow_b_001", ["failed"])
    _run(tmp_path, "2026-12-10_12-00-00_flow_c_001", ["healed"])
    _run(tmp_path, "2026-12-10_13-00-00_flow_d_001", ["passed"], finished=False)
    got = agent_api.run_summary("2026-12-08", stepper_root=tmp_path)
    assert got["runs"] == 5 and got["finished"] == 4 and got["incomplete"] == 1
    assert got["pass_rate"] == 0.5
    assert got["failing_now"] == ["flow_b"]
    assert got["last_run"]["flow"] == "flow_d"


def test_run_summary_with_no_runs_has_no_rate(tmp_path):
    (tmp_path / "reports").mkdir()
    got = agent_api.run_summary("2026-12-08", stepper_root=tmp_path)
    assert got["runs"] == 0 and got["pass_rate"] is None and got["last_run"] is None
