"""The schedule operations in agent_api: save, install, roll back, run.

Never a real scheduler: a fake `crontab` sits first on PATH (its table is a file),
HOME and STEPPER_HOME are temp folders.
"""
import json
import os
import stat
import sys

import pytest

from stepper import agent_api
from stepper.bootstrap import project
from stepper.schedules import fire, store

_CRONTAB = """#!{python}
import os, sys
table = os.environ["CRONTAB_FILE"]
args = sys.argv[1:]
if args == ["-l"]:
    if os.environ.get("CRONTAB_FAIL_READ"):
        sys.stderr.write("crontab: cannot read the table\\n")
        sys.exit(2)
    if not os.path.exists(table):
        sys.stderr.write("no crontab for tester\\n")
        sys.exit(1)
    sys.stdout.write(open(table).read())
else:
    data = sys.stdin.read()
    if os.environ.get("CRONTAB_FAIL_WRITE") and "stepper-schedule" in data:
        sys.stderr.write("crontab: cannot write the table\\n")
        sys.exit(1)
    open(table, "w").write(data)
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    tool = bindir / "crontab"
    tool.write_text(_CRONTAB.format(python=sys.executable))
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    home = tmp_path / "home"
    home.mkdir()
    folder, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("CRONTAB_FILE", str(tmp_path / "table"))
    monkeypatch.setenv("STEPPER_DB_PATH", str(tmp_path / "stepper.db"))
    monkeypatch.delenv("CRONTAB_FAIL_READ", raising=False)
    monkeypatch.delenv("CRONTAB_FAIL_WRITE", raising=False)
    monkeypatch.setattr("platform.system", lambda: "Linux")
    return type("Env", (), {"project": folder, "table": tmp_path / "table", "mp": monkeypatch})


def _lines(env):
    if not env.table.exists():
        return []
    return [l for l in env.table.read_text().splitlines() if "stepper-schedule:" in l]


def _add(**over):
    args = {"flows": ["db_smoke"], "kind": "daily", "at": "09:00"}
    args.update(over)
    got = agent_api.add_schedule(args.pop("flows"), args.pop("kind"), **args)
    assert got["added"] is True, got
    return got["schedule"]


def _saved(env):
    return json.loads((env.project / "schedules.json").read_text())["schedules"]


def test_add_writes_the_file_and_the_crontab_line(env):
    s = _add()
    assert [e["id"] for e in _saved(env)] == [s["id"]]
    (line,) = _lines(env)
    assert line.startswith("0 9 * * *")
    assert f"schedule fire {s['id']}" in line
    assert s["job"] == {"backend": "cron", "path": "crontab"}
    assert s["next_run"] and s["last"] is None


@pytest.mark.parametrize("kwargs, text", [
    (dict(flows=["not_a_flow"]), "no workflow named 'not_a_flow'"),
    (dict(at="25:00"), "25:00"),
    (dict(kind="weekly", days=["mon", "funday"]), "funday"),
    (dict(kind="every", every_hours=5), "every_hours must be one of 1, 2, 3, 4, 6, 8, 12"),
])
def test_a_refusal_writes_nothing(env, kwargs, text):
    args = {"flows": ["db_smoke"], "kind": "daily", "at": "09:00"}
    args.update(kwargs)
    got = agent_api.add_schedule(args.pop("flows"), args.pop("kind"), **args)
    assert got["added"] is False and text in got["error"]
    assert not (env.project / "schedules.json").exists()
    assert not env.table.exists()


def test_an_unknown_flow_keeps_did_you_mean(env):
    got = agent_api.add_schedule(["db_smok"], "daily", at="09:00")
    assert got["added"] is False and "db_smoke" in got["did_you_mean"]


def test_a_failing_install_leaves_no_entry(env):
    env.mp.setenv("CRONTAB_FAIL_WRITE", "1")
    got = agent_api.add_schedule(["db_smoke"], "daily", at="09:00")
    assert got["added"] is False and "cannot write the table" in got["error"]
    assert agent_api.list_schedules()["schedules"] == []
    assert _lines(env) == []


def test_pause_removes_the_line_and_keeps_the_entry_resume_restores_it(env):
    s = _add()
    got = agent_api.pause_schedule(s["id"])
    assert got["paused"] is True and got["schedule"]["next_run"] is None
    assert _lines(env) == [] and len(_saved(env)) == 1
    got = agent_api.resume_schedule(s["id"])
    assert got["paused"] is False and got["schedule"]["next_run"]
    assert len(_lines(env)) == 1 and _saved(env)[0]["paused"] is False


def test_a_failing_resume_stays_paused(env):
    s = _add()
    agent_api.pause_schedule(s["id"])
    env.mp.setenv("CRONTAB_FAIL_WRITE", "1")
    got = agent_api.resume_schedule(s["id"])
    assert "error" in got and _saved(env)[0]["paused"] is True


def test_a_failing_pause_edit_puts_the_job_back(env):
    s = _add()

    def broken(project, change):
        raise store.ScheduleFileError("cannot write schedules.json")
    env.mp.setattr(store, "edit", broken)
    got = agent_api.pause_schedule(s["id"])
    assert "error" in got and len(_lines(env)) == 1
    assert _saved(env)[0]["paused"] is False


def test_schedules_follow_a_callers_stepper_root(env, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    assert agent_api.list_schedules(stepper_root=other)["path"] == str(other / "schedules.json")
    assert agent_api.list_schedules()["path"] == str(env.project / "schedules.json")


def test_update_replaces_the_job_and_keeps_paused(env):
    s = _add()
    got = agent_api.update_schedule(s["id"], ["noop_smoke"], "daily", at="11:30")
    assert got["updated"] is True and got["schedule"]["flows"] == ["noop_smoke"]
    (line,) = _lines(env)
    assert line.startswith("30 11 * * *")
    agent_api.pause_schedule(s["id"])
    got = agent_api.update_schedule(s["id"], ["db_smoke"], "daily", at="10:00")
    assert got["schedule"]["paused"] is True and _lines(env) == []


def test_update_refusal_changes_nothing(env):
    s = _add()
    before = (env.project / "schedules.json").read_bytes()
    got = agent_api.update_schedule(s["id"], ["not_a_flow"], "daily", at="10:00")
    assert got["updated"] is False and "no workflow named" in got["error"]
    assert (env.project / "schedules.json").read_bytes() == before


def test_remove_removes_both_and_the_last_result_but_not_the_log(env):
    s = _add()
    agent_api.run_schedule(s["id"])
    log = env.project / "schedules" / f"{s['id']}.log"
    log.write_text("kept\n")
    assert (env.project / "schedules" / f"{s['id']}.last.json").is_file()
    got = agent_api.remove_schedule(s["id"])
    assert got == {"removed": True, "id": s["id"]}
    assert _lines(env) == [] and _saved(env) == []
    assert not (env.project / "schedules" / f"{s['id']}.last.json").exists()
    assert log.read_text() == "kept\n"


def test_a_failing_uninstall_keeps_the_entry(env):
    s = _add()
    env.mp.setenv("CRONTAB_FAIL_READ", "1")
    got = agent_api.remove_schedule(s["id"])
    assert got["removed"] is False and "crontab" in got["error"]
    assert len(_saved(env)) == 1


def test_list_carries_next_run_last_and_job(env):
    s = _add()
    agent_api.run_schedule(s["id"])
    (row,) = agent_api.list_schedules()["schedules"]
    assert row["last"]["status"] == "passed" and row["job"]["backend"] == "cron"
    assert row["next_run"]


def test_a_paused_schedule_lists_without_a_job_or_next_run(env):
    s = _add()
    agent_api.pause_schedule(s["id"])
    (row,) = agent_api.list_schedules()["schedules"]
    assert row["next_run"] is None and row["job"] is None


def test_an_invalid_schedules_file_is_an_error_and_is_not_overwritten(env):
    (env.project / "schedules.json").write_text("{nope")
    got = agent_api.list_schedules()
    assert got["schedules"] == [] and "schedules.json" in got["error"]
    got = agent_api.add_schedule(["db_smoke"], "daily", at="09:00")
    assert got["added"] is False
    assert (env.project / "schedules.json").read_text() == "{nope"
    assert not env.table.exists()


def test_run_schedule_makes_a_report_and_writes_the_last_result(env):
    s = _add()
    got = agent_api.run_schedule(s["id"])
    assert got["ran"] is True and got["status"] == "passed"
    (run,) = got["runs"]
    assert run["flow"] == "db_smoke" and run["status"] == "passed"
    assert (env.project / "reports" / run["run_id"] / "summary.json").is_file()
    assert store.read_last(env.project, s["id"])["runs"] == got["runs"]


def test_a_flow_that_vanished_fails_and_the_next_flow_still_runs(env):
    s = _add(flows=["db_smoke", "noop_smoke"])
    entries = store.load(env.project)
    entries[0]["flows"] = ["gone_flow", "noop_smoke"]
    store.edit(env.project, lambda _old: entries)
    got = agent_api.run_schedule(s["id"])
    assert got["status"] == "failed"
    assert got["runs"][0]["flow"] == "gone_flow" and got["runs"][0]["status"] == "failed"
    assert "no workflow named" in got["runs"][0]["error"]
    assert got["runs"][1]["flow"] == "noop_smoke" and got["runs"][1]["run_id"]


def test_the_overall_status_follows_the_runs():
    assert fire.overall([{"status": "passed"}, {"status": "healed"}]) == "passed"
    assert fire.overall([{"status": "passed"}, {"status": "failed"}]) == "failed"
    assert fire.overall([{"status": "incomplete"}]) == "failed"


def test_no_project_is_an_error_not_a_raise(tmp_path, monkeypatch):
    monkeypatch.delenv("STEPPER_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(project, "is_source_checkout", lambda: False)
    assert "error" in agent_api.list_schedules()
    assert agent_api.add_schedule(["db_smoke"], "daily", at="09:00")["added"] is False
    assert "error" in agent_api.run_schedule("0badc0de")


def test_an_unknown_id_is_an_error(env):
    for got in (agent_api.remove_schedule("0badc0de"), agent_api.pause_schedule("0badc0de"),
                agent_api.resume_schedule("0badc0de"), agent_api.run_schedule("0badc0de"),
                agent_api.update_schedule("0badc0de", ["db_smoke"], "daily", at="09:00")):
        assert "no schedule '0badc0de'" in got["error"]
