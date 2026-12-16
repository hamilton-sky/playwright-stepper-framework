"""Story 1: Schedule flows from the CLI."""
import json
import os
import plistlib
import re
import subprocess
import sys

import pytest

from conftest import (ID_RE, REPO, add_cli, assert_refused, cli, make_run, project_flow,
                      schedule_ids)

DATE_TIME = r"\d{{4}}-\d{{2}}-\d{{2}} {t}"


def cron_lines(env):
    return [l for l in env.table.read_text().splitlines() if "stepper-schedule:" in l]


def cron_fields(line):
    parts = line.split(None, 5)
    return parts[:5], parts[5]


def sched(env):
    from stepper import agent_api
    return agent_api.list_schedules()["schedules"]


# `stepper schedule add --flow db_smoke --daily 09:00` prints the new schedule's id,
# its next run time and the OS job it installed, and exits 0.
def test_add_daily_prints_id_next_run_and_job(env):
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--daily", "09:00")
    assert p.returncode == 0, p.out
    sid = ID_RE.search(p.out)
    assert sid, p.out
    assert re.search(DATE_TIME.format(t="09:00"), p.out), p.out
    assert "cron" in p.out
    saved = json.loads(env.schedules_json.read_text())
    entries = saved["schedules"] if isinstance(saved, dict) else saved
    assert [e["id"] for e in entries] == [sid.group(0)]
    assert entries[0]["flows"] == ["db_smoke"] and entries[0]["at"] == "09:00"
    (line,) = cron_lines(env)
    fields, command = cron_fields(line)
    assert fields == ["0", "9", "*", "*", "*"]
    assert f"-m stepper schedule fire {sid.group(0)}" in command


# The OS job runs `<python> -m stepper schedule fire <id>` with STEPPER_HOME set to the
# project, in the project folder, and appends its stdout and stderr to
# `<project>/schedules/<id>.log` (the crontab line ends `>> '<log>' 2>&1`).
def test_cron_line_runs_fire_in_the_project_and_logs_to_the_schedule_log(env):
    sid = add_cli(env, "db_smoke")
    (line,) = cron_lines(env)
    log = env.proj / "schedules" / f"{sid}.log"
    assert f"cd '{env.proj}'" in line
    assert f"STEPPER_HOME='{env.proj}'" in line
    assert f">> '{log}' 2>&1" in line
    assert line.endswith(f"# stepper-schedule:{sid}")


# `--flow` may be given several times; the flows run one after another, in that order,
# each as its own `stepper run`, each writing its own report.
def test_several_flows_run_in_order_each_with_its_own_report(env):
    sid = add_cli(env, "noop_smoke", "db_smoke")
    p = cli(env, "schedule", "run-now", sid)
    assert p.returncode == 0, p.out
    last = sched(env)[0]["last"]
    assert [r["flow"] for r in last["runs"]] == ["noop_smoke", "db_smoke"]
    ids = [r["run_id"] for r in last["runs"]]
    assert len(set(ids)) == 2
    for rid in ids:
        assert (env.reports / rid).is_dir()
    assert "_noop_smoke_" in ids[0]
    assert "_db_smoke_" in ids[1]
    assert p.out.index(ids[0]) < p.out.index(ids[1])


# `--weekly mon,wed,fri --at 07:30` is another kind.
def test_weekly_kind(env):
    sid = add_cli(env, "db_smoke", spec=("--weekly", "mon,wed,fri", "--at", "07:30"))
    s = sched(env)[0]
    assert s["kind"] == "weekly" and s["days"] == ["mon", "wed", "fri"] and s["at"] == "07:30"
    (line,) = cron_lines(env)
    fields, _ = cron_fields(line)
    assert fields[:2] == ["30", "7"]
    assert fields[4].lower() in ("1,3,5", "mon,wed,fri")


# `--every N [--at HH:MM]` is another kind; --at defaults to 00:00.
def test_every_kind_with_and_without_at(env):
    add_cli(env, "db_smoke", spec=("--every", "6", "--at", "00:15"))
    s = sched(env)[0]
    assert s["kind"] == "every" and s["every_hours"] == 6 and s["at"] == "00:15"
    (line,) = cron_lines(env)
    fields, _ = cron_fields(line)
    assert fields[0] == "15"
    assert set(fields[1].split(",")) == {"0", "6", "12", "18"}


def test_every_defaults_to_midnight(env):
    add_cli(env, "db_smoke", spec=("--every", "4"))
    assert sched(env)[0]["at"] == "00:00"
    (line,) = cron_lines(env)
    fields, _ = cron_fields(line)
    assert fields[0] == "0"
    assert set(fields[1].split(",")) == {"0", "4", "8", "12", "16", "20"}


# Exactly one of --daily, --weekly, --every is required.
@pytest.mark.parametrize("spec", [
    (),
    ("--daily", "09:00", "--every", "6"),
    ("--daily", "09:00", "--weekly", "mon", "--at", "09:00"),
])
def test_exactly_one_kind_is_required(env, spec):
    p = cli(env, "schedule", "add", "--flow", "db_smoke", *spec)
    assert_refused(p)
    assert schedule_ids(env) == []
    assert not env.table.exists()


# `--at` is required with `--weekly`, refused with `--daily`.
def test_at_is_required_with_weekly(env):
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--weekly", "mon")
    assert_refused(p)
    assert schedule_ids(env) == [] and not env.table.exists()


def test_at_is_refused_with_daily(env):
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--daily", "09:00", "--at", "10:00")
    assert_refused(p)
    assert schedule_ids(env) == [] and not env.table.exists()


# A flow name that does not resolve (`no workflow named 'x'`), a bad time (`25:00`), an
# unknown weekday, or an `--every` value other than 1, 2, 3, 4, 6, 8 or 12 is refused
# with exit 1, an `error:` line, and nothing written.
@pytest.mark.parametrize("args,message", [
    (["--flow", "not_a_flow", "--daily", "09:00"], "no workflow named 'not_a_flow'"),
    (["--flow", "db_smoke", "--daily", "25:00"], "25:00"),
    (["--flow", "db_smoke", "--weekly", "mon,funday", "--at", "09:00"], "funday"),
    (["--flow", "db_smoke", "--every", "5"], "error: --every must be one of 1, 2, 3, 4, 6, 8, 12"),
    (["--flow", "db_smoke", "--every", "24"], "error: --every must be one of 1, 2, 3, 4, 6, 8, 12"),
])
def test_bad_values_are_refused_and_nothing_is_written(env, args, message):
    p = cli(env, "schedule", "add", *args)
    assert p.returncode == 1, p.out
    assert any(l.startswith("error:") for l in p.out.splitlines()), p.out
    assert message in p.out, p.out
    assert not env.schedules_json.exists() or schedule_ids(env) == []
    assert not env.table.exists()
    assert not (env.home / "Library").exists()


# `stepper schedule list` prints one line per schedule: id, kind and time, flows,
# `paused` when paused, the next run time, and the last result.
def test_list_prints_one_line_per_schedule(env):
    a = add_cli(env, "db_smoke", spec=("--daily", "09:00"))
    b = add_cli(env, "noop_smoke", "db_smoke", spec=("--weekly", "mon", "--at", "07:30"))
    cli(env, "schedule", "pause", b)
    p = cli(env, "schedule", "list")
    assert p.returncode == 0, p.out
    lines = {sid: [l for l in p.stdout.splitlines() if sid in l] for sid in (a, b)}
    assert len(lines[a]) == 1 and len(lines[b]) == 1, p.out
    assert "09:00" in lines[a][0] and "db_smoke" in lines[a][0]
    assert re.search(DATE_TIME.format(t="09:00"), lines[a][0])
    assert "paused" not in lines[a][0].lower()
    assert "07:30" in lines[b][0] and "noop_smoke" in lines[b][0] and "db_smoke" in lines[b][0]
    assert "paused" in lines[b][0].lower()


def test_list_shows_the_last_result_with_status_and_run_ids(env):
    sid = add_cli(env, "db_smoke")
    assert cli(env, "schedule", "run-now", sid).returncode == 0
    run_id = sched(env)[0]["last"]["runs"][0]["run_id"]
    p = cli(env, "schedule", "list")
    line = [l for l in p.stdout.splitlines() if sid in l][0]
    assert "passed" in line.lower()
    assert run_id in line


def test_list_json_prints_the_list_schedules_answer(env):
    sid = add_cli(env, "db_smoke")
    p = cli(env, "schedule", "list", "--json")
    assert p.returncode == 0, p.out
    out = json.loads(p.stdout)
    assert [s["id"] for s in out["schedules"]] == [sid]
    assert out["path"] == str(env.schedules_json)
    assert out["schedules"] == sched(env)


# `pause <id>` removes the OS job and marks the schedule paused; `resume <id>` installs
# it again; `remove <id>` removes the OS job and the entry.
def test_pause_resume_remove(env):
    sid = add_cli(env, "db_smoke")
    assert len(cron_lines(env)) == 1
    p = cli(env, "schedule", "pause", sid)
    assert p.returncode == 0, p.out
    assert cron_lines(env) == []
    assert sched(env)[0]["paused"] is True
    p = cli(env, "schedule", "resume", sid)
    assert p.returncode == 0, p.out
    assert len(cron_lines(env)) == 1
    assert sched(env)[0]["paused"] is False
    p = cli(env, "schedule", "remove", sid)
    assert p.returncode == 0, p.out
    assert cron_lines(env) == []
    assert sched(env) == []


# An unknown id exits 1 with `error: no schedule '<id>'`.
@pytest.mark.parametrize("verb", ["pause", "resume", "remove", "run-now"])
def test_unknown_id_is_refused(env, verb):
    p = cli(env, "schedule", verb, "deadbeef")
    assert p.returncode == 1, p.out
    assert "error: no schedule 'deadbeef'" in p.out


# `run-now <id>` runs the schedule's flows now, in the foreground, prints each flow's run
# id and status, records the result as the schedule's last result, and exits 0 when
# every run passed, 1 otherwise. It works on a paused schedule.
def test_run_now_runs_prints_and_records(env):
    sid = add_cli(env, "db_smoke")
    p = cli(env, "schedule", "run-now", sid)
    assert p.returncode == 0, p.out
    last = sched(env)[0]["last"]
    assert last["status"] == "passed"
    (run,) = last["runs"]
    assert run["flow"] == "db_smoke" and run["status"] == "passed"
    assert run["run_id"] in p.out and "passed" in p.out
    assert (env.reports / run["run_id"] / "summary.json").is_file()


def test_run_now_works_on_a_paused_schedule(env):
    sid = add_cli(env, "db_smoke")
    cli(env, "schedule", "pause", sid)
    p = cli(env, "schedule", "run-now", sid)
    assert p.returncode == 0, p.out
    assert sched(env)[0]["paused"] is True
    assert sched(env)[0]["last"]["status"] == "passed"


def test_run_now_exits_1_when_a_run_did_not_pass(env):
    path = project_flow("my_noop_flow")
    sid = add_cli(env, "my_noop_flow")
    path.unlink()
    p = cli(env, "schedule", "run-now", sid)
    assert p.returncode == 1, p.out
    assert sched(env)[0]["last"]["status"] == "failed"


# `fire` does what `run-now` does, but for a paused schedule runs nothing, prints
# `schedule <id> is paused; nothing ran` on stdout and exits 0.
def test_fire_runs_like_run_now_and_writes_only_the_last_result(env):
    sid = add_cli(env, "db_smoke")
    before_json = env.schedules_json.read_bytes()
    before = set(p.name for p in env.schedules_dir.glob("*")) if env.schedules_dir.exists() else set()
    p = cli(env, "schedule", "fire", sid)
    assert p.returncode == 0, p.out
    assert env.schedules_json.read_bytes() == before_json
    after = set(p.name for p in env.schedules_dir.glob("*"))
    assert after - before == {f"{sid}.last.json"}
    last = json.loads((env.schedules_dir / f"{sid}.last.json").read_text())
    assert last["status"] == "passed"
    assert last["runs"][0]["flow"] == "db_smoke" and last["runs"][0]["run_id"]
    assert "at" in last
    assert (env.reports / last["runs"][0]["run_id"]).is_dir()


def test_fire_on_a_paused_schedule_runs_nothing(env):
    sid = add_cli(env, "db_smoke")
    cli(env, "schedule", "pause", sid)
    p = cli(env, "schedule", "fire", sid)
    assert p.returncode == 0, p.out
    assert p.stdout.strip() == f"schedule {sid} is paused; nothing ran"
    assert not list(env.reports.glob("*"))
    assert not (env.schedules_dir / f"{sid}.last.json").exists()


# for an id that is not in schedules.json it prints `error: no schedule '<id>'; remove its
# OS job with ...` on stderr and exits 1.
def test_fire_for_an_orphaned_id(env):
    p = cli(env, "schedule", "fire", "0badc0de")
    assert p.returncode == 1, p.out
    assert p.stderr.startswith("error: no schedule '0badc0de'; remove its OS job with"), p.out
    assert not list(env.reports.glob("*"))


# The OS job on macOS: the plist sets StandardOutPath and StandardErrorPath to the log,
# runs fire, with STEPPER_HOME, in the project folder.
def test_macos_plist_runs_fire_with_home_cwd_and_log(env):
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--daily", "09:00", shim_system="Darwin")
    assert p.returncode == 0, p.out
    sid = ID_RE.search(p.out).group(0)
    plist = env.home / "Library" / "LaunchAgents" / f"com.stepper.schedule.{sid}.plist"
    assert plist.is_file()
    data = plistlib.loads(plist.read_bytes())
    args = data["ProgramArguments"]
    assert args[-5:] == ["-m", "stepper", "schedule", "fire", sid]
    assert data["EnvironmentVariables"]["STEPPER_HOME"] == str(env.proj)
    assert data["WorkingDirectory"] == str(env.proj)
    log = str(env.proj / "schedules" / f"{sid}.log")
    assert data["StandardOutPath"] == log and data["StandardErrorPath"] == log
    cal = data["StartCalendarInterval"]
    cal = cal if isinstance(cal, list) else [cal]
    assert [(c["Hour"], c["Minute"]) for c in cal] == [(9, 0)]
    assert not env.table.exists()


def test_macos_pause_resume_remove_manage_the_plist(env):
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--weekly", "mon,wed,fri", "--at",
            "07:30", shim_system="Darwin")
    sid = ID_RE.search(p.out).group(0)
    plist = env.home / "Library" / "LaunchAgents" / f"com.stepper.schedule.{sid}.plist"
    cal = plistlib.loads(plist.read_bytes())["StartCalendarInterval"]
    cal = cal if isinstance(cal, list) else [cal]
    assert {(c["Weekday"], c["Hour"], c["Minute"]) for c in cal} == {(1, 7, 30), (3, 7, 30), (5, 7, 30)}
    assert cli(env, "schedule", "pause", sid, shim_system="Darwin").returncode == 0
    assert not plist.exists()
    assert cli(env, "schedule", "resume", sid, shim_system="Darwin").returncode == 0
    assert plist.is_file()
    assert cli(env, "schedule", "remove", sid, shim_system="Darwin").returncode == 0
    assert not plist.exists()
    log = (env.logs / "launchctl.log").read_text()
    assert "bootstrap" in log and "bootout" in log


def test_macos_every_hours_writes_exact_times(env):
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--every", "6", "--at", "00:15",
            shim_system="Darwin")
    sid = ID_RE.search(p.out).group(0)
    plist = env.home / "Library" / "LaunchAgents" / f"com.stepper.schedule.{sid}.plist"
    cal = plistlib.loads(plist.read_bytes())["StartCalendarInterval"]
    assert {(c["Hour"], c["Minute"]) for c in cal} == {(0, 15), (6, 15), (12, 15), (18, 15)}


# Windows: a task \Stepper\<id> from an XML file with StartWhenAvailable, plus a .cmd wrapper.
def test_windows_task_is_registered_from_xml_and_a_cmd_wrapper(env):
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--every", "6", "--at", "00:15",
            shim_system="Windows")
    assert p.returncode == 0, p.out
    sid = ID_RE.search(p.out).group(0)
    xml = env.schedules_dir / f"{sid}.xml"
    cmd = env.schedules_dir / f"{sid}.cmd"
    assert xml.is_file() and cmd.is_file()
    text = xml.read_bytes().decode("utf-16")
    assert "StartWhenAvailable" in text
    assert "PT6H" in text and "PT18H" in text
    body = cmd.read_text()
    assert "STEPPER_HOME" in body and str(env.proj) in body
    assert f"schedule fire {sid}" in body
    log = (env.logs / "schtasks.log").read_text()
    assert "/Create" in log and "/XML" in log and f"\\Stepper\\{sid}" in log
    assert cli(env, "schedule", "remove", sid, shim_system="Windows").returncode == 0
    assert "/Delete" in (env.logs / "schtasks.log").read_text()


# Every command here needs a project folder, as `run` does.
def test_schedule_commands_need_a_project_folder(env, monkeypatch):
    from stepper import agent_api
    from stepper.bootstrap import project
    monkeypatch.delenv("STEPPER_HOME")
    monkeypatch.chdir(env.tmp)
    monkeypatch.setattr(project, "is_source_checkout", lambda: False)
    r = agent_api.list_schedules()
    assert r["schedules"] == [] and "error" in r
    r = agent_api.add_schedule(["db_smoke"], "daily", at="09:00")
    assert r["added"] is False and "error" in r
    assert not env.table.exists()
