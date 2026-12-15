"""Edge cases: the rows of the spec's edge cases table that a test can reach.

The sleeping-Mac and powered-off-PC rows (launchd coalescing, a Linux machine that is
off) are properties of the operating system, not of anything a test can run here.
"""
import json
import subprocess
import sys
import os

import pytest

from conftest import ID_RE, REPO, add_cli, cli, project_flow


def api():
    from stepper import agent_api
    return agent_api


def sched_count(env):
    return len(api().list_schedules()["schedules"])


OTHER = "MAILTO=me@example.com\n# my own job\n0 1 * * * /usr/bin/backup --now\n\n*/5 * * * * echo hi  \n"


# The crontab cannot be read (`crontab -l` fails for any reason but "no crontab for"):
# nothing is written to it; add/pause/remove fails with the tool's message; schedules.json
# unchanged.
def test_an_unreadable_crontab_is_never_written(env):
    sid = add_cli(env, "db_smoke")
    table = env.table.read_bytes()
    saved = env.schedules_json.read_bytes()
    writes = (env.table.parent / "crontab.table.writes").read_bytes()
    env.mp.setenv("CRONTAB_FAIL", "1")
    for verb in ("pause", "remove"):
        p = cli(env, "schedule", verb, sid)
        assert p.returncode == 1, p.out
        assert "cannot read the table" in p.out
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--daily", "10:00")
    assert p.returncode == 1, p.out
    assert "cannot read the table" in p.out
    assert env.table.read_bytes() == table
    assert (env.table.parent / "crontab.table.writes").read_bytes() == writes
    assert env.schedules_json.read_bytes() == saved


def test_no_crontab_for_the_user_is_not_an_error(env):
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--daily", "09:00")
    assert p.returncode == 0, p.out
    assert env.table.is_file()


# The user's crontab has other lines: kept byte for byte; only lines ending
# `# stepper-schedule:<id>` for this id are replaced or removed.
def test_other_crontab_lines_are_kept_byte_for_byte(env):
    env.table.write_text(OTHER)
    a = add_cli(env, "db_smoke", spec=("--daily", "09:00"))
    b = add_cli(env, "noop_smoke", spec=("--daily", "10:00"))
    table = env.table.read_text()
    assert table.startswith(OTHER)
    assert table.count("stepper-schedule:") == 2
    cli(env, "schedule", "pause", a)
    table = env.table.read_text()
    assert table.startswith(OTHER)
    assert f"stepper-schedule:{a}" not in table and f"stepper-schedule:{b}" in table
    cli(env, "schedule", "resume", a)
    assert f"stepper-schedule:{a}" in env.table.read_text()
    cli(env, "schedule", "remove", a)
    cli(env, "schedule", "remove", b)
    assert env.table.read_text() == OTHER


# OS job install fails after the entry was saved: the entry is removed again; the error is
# reported; nothing half-made remains.
def test_a_failed_install_leaves_nothing_behind(env):
    env.table.write_text(OTHER)
    env.mp.setenv("CRONTAB_FAIL_WRITE", "1")
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--daily", "09:00")
    assert p.returncode == 1, p.out
    assert "error:" in p.out and "cannot write the table" in p.out
    assert sched_count(env) == 0
    assert env.table.read_text() == OTHER
    assert not list(env.schedules_dir.glob("*")) if env.schedules_dir.exists() else True


def test_a_failed_launchd_install_leaves_nothing_behind(env):
    env.mp.setenv("LAUNCHCTL_FAIL", "1")
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--daily", "09:00", shim_system="Darwin")
    assert p.returncode == 1, p.out
    assert "error:" in p.out
    assert sched_count(env) == 0
    agents = env.home / "Library" / "LaunchAgents"
    assert not agents.exists() or not list(agents.glob("com.stepper.schedule.*"))


# OS job removal fails on `remove`: the entry is kept so the user can retry; the error names
# the job.
def test_a_failed_removal_keeps_the_entry_and_names_the_job(env):
    sid = add_cli(env, "db_smoke")
    env.mp.setenv("CRONTAB_FAIL_WRITE", "1")
    p = cli(env, "schedule", "remove", sid)
    assert p.returncode == 1, p.out
    assert sid in p.out or "crontab" in p.out
    assert "error:" in p.out
    assert [s["id"] for s in api().list_schedules()["schedules"]] == [sid]
    env.mp.delenv("CRONTAB_FAIL_WRITE")
    assert cli(env, "schedule", "remove", sid).returncode == 0
    assert sched_count(env) == 0


# A scheduled flow was deleted or renamed since: that flow's entry in the last result is
# {"flow", "status": "failed", "error": "no workflow named ..."}; later flows still run.
def test_a_deleted_flow_fails_alone_and_later_flows_still_run(env):
    path = project_flow("my_noop_flow")
    sid = add_cli(env, "my_noop_flow", "db_smoke")
    path.unlink()
    p = cli(env, "schedule", "fire", sid)
    assert p.returncode == 1, p.out
    last = json.loads((env.schedules_dir / f"{sid}.last.json").read_text())
    first, second = last["runs"]
    assert first["flow"] == "my_noop_flow" and first["status"] == "failed"
    assert "no workflow named" in first["error"]
    assert second["flow"] == "db_smoke" and second["status"] == "passed" and second["run_id"]
    assert last["status"] == "failed"


# Two writers change schedules.json at once (UI and CLI): serialised by a lock file; neither
# loses the other's change.
def test_concurrent_adds_lose_nothing(env):
    e = dict(os.environ)
    e["PYTHONPATH"] = str(REPO)
    procs = [subprocess.Popen([sys.executable, "-m", "stepper", "schedule", "add", "--flow",
                               "db_smoke", "--daily", f"0{i}:00"], env=e, cwd=str(env.tmp),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for i in range(5)]
    outs = [(p.communicate(timeout=300), p.returncode) for p in procs]
    assert [rc for _, rc in outs] == [0] * 5, outs
    assert sorted(s["at"] for s in api().list_schedules()["schedules"]) == \
        [f"0{i}:00" for i in range(5)]


# schedules.json is hand-edited and invalid: `list_schedules` answers with an `error` naming
# the file and the problem; add/remove refuse rather than overwrite it.
def test_an_invalid_schedules_json_is_reported_and_never_overwritten(env):
    env.schedules_json.write_text("{ not json at all")
    r = api().list_schedules()
    assert r["schedules"] == [] and "schedules.json" in r["error"]
    r = api().add_schedule(["db_smoke"], "daily", at="09:00")
    assert r["added"] is False and "schedules.json" in r["error"]
    r = api().remove_schedule("0badc0de")
    assert r.get("removed") is not True and "error" in r
    assert env.schedules_json.read_text() == "{ not json at all"
    assert not env.table.exists()
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--daily", "09:00")
    assert p.returncode == 1 and "schedules.json" in p.out
    assert env.schedules_json.read_text() == "{ not json at all"


# The project path contains a newline (any OS), or `"` / `%` (Windows): add refuses with a
# message naming the character; nothing installed.
def test_a_newline_in_the_project_path_is_refused(env, tmp_path):
    from stepper.bootstrap import project
    odd = tmp_path / "pro\nject"
    odd.mkdir()
    project.init_project(odd)
    env.mp.setenv("STEPPER_HOME", str(odd.resolve()))
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--daily", "09:00")
    assert p.returncode == 1, p.out
    assert "newline" in p.out.lower() or "\\n" in p.out
    assert not env.table.exists()
    r = api().list_schedules()
    assert r["schedules"] == []


@pytest.mark.parametrize("char", ['"', "%"])
def test_quote_and_percent_in_the_project_path_are_refused_on_windows(env, tmp_path, char):
    import platform
    from stepper.bootstrap import project
    odd = tmp_path / f"pro{char}ject"
    odd.mkdir()
    project.init_project(odd)
    env.mp.setenv("STEPPER_HOME", str(odd.resolve()))
    env.mp.setattr(platform, "system", lambda: "Windows")
    r = api().add_schedule(["db_smoke"], "daily", at="09:00")
    assert r["added"] is False and char in r["error"]
    assert not (env.logs / "schtasks.log").exists()
    assert api().list_schedules()["schedules"] == []
