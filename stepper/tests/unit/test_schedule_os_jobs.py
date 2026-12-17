"""The OS job backends: launchd, crontab, Task Scheduler. Never a real scheduler:
fake tools sit first on PATH and record their argv and stdin; HOME is a temp folder."""
import json
import os
import plistlib
import sys
import xml.etree.ElementTree as ET  # nosec B405 - parses XML the code under test wrote to tmp_path
from pathlib import Path

import pytest

from stepper.tests.unit.fake_tools import install_fake_tool

from stepper.bootstrap import project

_FAKE = """#!{python}
import json, os, sys
d = os.environ["FAKE_DIR"]
name = os.path.splitext(os.path.basename(sys.argv[0]))[0]
args = sys.argv[1:]
stdin = "" if sys.stdin.isatty() else sys.stdin.buffer.read().decode("utf-8", "surrogateescape")
with open(os.path.join(d, name + ".calls"), "a") as f:
    f.write(json.dumps({{"argv": args, "stdin": stdin}}) + "\\n")
if name == "crontab":
    table = os.path.join(d, "crontab.table")
    if args == ["-l"]:
        if os.path.exists(os.path.join(d, "crontab.fail_list")):
            sys.stderr.write("crontab: cannot read the table\\n")
            sys.exit(2)
        if not os.path.exists(table):
            sys.stderr.write("no crontab for tester\\n")
            sys.exit(1)
        sys.stdout.buffer.write(open(table, "rb").read())
    else:
        with open(table, "wb") as f:
            f.write(stdin.encode("utf-8", "surrogateescape"))
elif name == "launchctl" and args and args[0] == "bootout":
    sys.exit(3)
elif name == "schtasks" and args and args[0] == "/Delete" and os.path.exists(os.path.join(d, "schtasks.fail_delete")):
    sys.stderr.write("ERROR: the task could not be deleted\\n")
    sys.exit(1)
elif name == "schtasks" and args and args[0] == "/Query" and os.path.exists(os.path.join(d, "schtasks.task_present")):
    sys.exit(0)
elif name == "schtasks" and args and args[0] == "/Query":
    sys.exit(1)
"""


@pytest.fixture
def env(tmp_path, monkeypatch):
    fake = tmp_path / "fake"
    bindir = tmp_path / "bin"
    fake.mkdir()
    bindir.mkdir()
    for tool in ("crontab", "launchctl", "schtasks"):
        install_fake_tool(bindir, tool, _FAKE.format(python=sys.executable))
    # launchd is macOS-only; its tests check the plist and the launchctl argv,
    # which name the user's uid, and Windows has no os.getuid.
    monkeypatch.setattr(os, "getuid", getattr(os, "getuid", lambda: 501), raising=False)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))   # Path.home() on Windows
    monkeypatch.setenv("FAKE_DIR", str(fake))
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ["PATH"])
    folder, _ = project.init_project(tmp_path / "proj")
    return type("Env", (), {"fake": fake, "home": home, "project": folder})


def _calls(env, tool):
    path = env.fake / f"{tool}.calls"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines()]


def _table(env):
    return (env.fake / "crontab.table").read_bytes()


def _entry(**over):
    base = {"id": "0badc0de", "kind": "daily", "at": "09:00",
            "flows": ["db_smoke"], "paused": False}
    base.update(over)
    return base


def _backend(name, monkeypatch):
    from stepper.schedules import os_jobs
    monkeypatch.setattr(os_jobs.platform, "system", lambda: name)
    return os_jobs.backend_for()


def _cron_line(env, entry=None):
    from stepper.schedules import os_jobs
    os_jobs.backend_for("Linux").install(entry or _entry(), env.project)
    lines = [l for l in _table(env).decode().splitlines() if l.endswith("# stepper-schedule:0badc0de")]
    assert len(lines) == 1
    return lines[0]


# ── backend_for ──────────────────────────────────────────────────────────────

def test_backend_for_reads_platform_at_call_time(env, monkeypatch):
    from stepper.schedules import os_jobs
    for system, path in (("Darwin", "launchd"), ("Linux", "cron"), ("Windows", "schtasks")):
        monkeypatch.setattr(os_jobs.platform, "system", lambda s=system: s)
        assert os_jobs.backend_for().name == path


def test_unknown_system_is_named(env):
    from stepper.schedules import os_jobs
    with pytest.raises(os_jobs.UnsupportedOS, match="Plan9"):
        os_jobs.backend_for("Plan9")


def test_job_command(env, monkeypatch):
    from stepper.schedules import os_jobs
    monkeypatch.setattr(project, "is_source_checkout", lambda: True)
    job = os_jobs.job_command(env.project, "0badc0de")
    assert job.argv == [sys.executable, "-m", "stepper", "schedule", "fire", "0badc0de"]
    assert Path(job.cwd) == env.project
    assert job.env["STEPPER_HOME"] == str(env.project)
    assert job.env["PYTHONPATH"] == str(project.PACKAGE_ROOT.parent)
    assert Path(job.log) == env.project / "schedules" / "0badc0de.log"
    monkeypatch.setattr(project, "is_source_checkout", lambda: False)
    assert "PYTHONPATH" not in os_jobs.job_command(env.project, "0badc0de").env


# ── cron ─────────────────────────────────────────────────────────────────────

def test_cron_daily_weekly_every(env, monkeypatch):
    monkeypatch.setattr(project, "is_source_checkout", lambda: False)
    daily = _cron_line(env)
    assert daily.startswith("0 9 * * * cd ")
    assert f"STEPPER_HOME='{env.project}'" in daily
    assert f"cd '{env.project}' && " in daily
    assert f">> '{env.project / 'schedules' / '0badc0de.log'}' 2>&1" in daily
    assert "-m stepper schedule fire 0badc0de >> " in daily
    assert daily.endswith(" 2>&1 # stepper-schedule:0badc0de")
    assert _cron_line(env, _entry(kind="weekly", days=["mon", "sat", "sun"])).startswith("0 9 * * 0,1,6 ")
    every = _entry(kind="every", every_hours=6, at="00:15")
    assert _cron_line(env, every).startswith("15 0,6,12,18 * * * ")
    assert _cron_line(env, _entry(kind="every", every_hours=12, at="05:30")).startswith("30 5,17 * * * ")


def test_cron_checkout_sets_pythonpath(env, monkeypatch):
    monkeypatch.setattr(project, "is_source_checkout", lambda: True)
    assert f"PYTHONPATH='{project.PACKAGE_ROOT.parent}' " in _cron_line(env)


def test_cron_quote_in_project_is_written_as_close_escape_reopen(env, tmp_path):
    folder, _ = project.init_project(tmp_path / "it's")
    from stepper.schedules import os_jobs
    os_jobs.backend_for("Linux").install(_entry(), folder)
    line = _table(env).decode()
    assert f"cd '{str(folder).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}' && " in line
    assert "it'\\''s" in line


def test_cron_install_is_one_line_per_id_and_keeps_the_rest(env):
    from stepper.schedules import os_jobs
    other = b"# my jobs\n\n*/5 * * * * echo hi  \n30 1 * * * /bin/other # stepper-schedule:aaaaaaaa\n"
    (env.fake / "crontab.table").write_bytes(other)
    backend = os_jobs.backend_for("Linux")
    assert backend.install(_entry(), env.project) == {"backend": "cron", "path": "crontab"}
    backend.install(_entry(at="10:00"), env.project)
    table = _table(env)
    assert table.startswith(other)
    assert table.count(b"# stepper-schedule:0badc0de") == 1
    assert b"0 10 * * * cd " in table
    backend.uninstall("0badc0de", env.project)
    assert _table(env) == other
    backend.uninstall("0badc0de", env.project)
    assert _table(env) == other


def test_cron_no_table_is_empty(env):
    from stepper.schedules import os_jobs
    backend = os_jobs.backend_for("Linux")
    backend.install(_entry(), env.project)
    assert _table(env).count(b"\n") == 1
    argv = [c["argv"] for c in _calls(env, "crontab")]
    assert argv == [["-l"], []]
    assert _calls(env, "crontab")[1]["stdin"].endswith("# stepper-schedule:0badc0de\n")


def test_cron_failing_list_writes_nothing(env):
    from stepper.schedules import os_jobs
    (env.fake / "crontab.fail_list").write_text("")
    for call in (lambda b: b.install(_entry(), env.project),
                 lambda b: b.uninstall("0badc0de", env.project)):
        with pytest.raises(os_jobs.JobError, match="crontab"):
            call(os_jobs.backend_for("Linux"))
    assert [c["argv"] for c in _calls(env, "crontab")] == [["-l"], ["-l"]]
    assert not (env.fake / "crontab.table").exists()


def test_cron_percent_in_project_is_escaped(env, tmp_path):
    folder, _ = project.init_project(tmp_path / "p%d")
    from stepper.schedules import os_jobs
    os_jobs.backend_for("Linux").install(_entry(), folder)
    line = _table(env).decode()
    assert "p\\%d" in line
    assert "p%d" not in line.replace("\\%", "")


def test_missing_tool_is_a_job_error(env, monkeypatch):
    from stepper.schedules import os_jobs
    monkeypatch.setenv("PATH", str(env.home))
    with pytest.raises(os_jobs.JobError, match="crontab"):
        os_jobs.backend_for("Linux").install(_entry(), env.project)


# ── launchd ──────────────────────────────────────────────────────────────────

def test_launchd_install_and_uninstall(env, monkeypatch):
    monkeypatch.setattr(project, "is_source_checkout", lambda: True)
    from stepper.schedules import os_jobs
    backend = os_jobs.backend_for("Darwin")
    result = backend.install(_entry(kind="weekly", days=["mon", "sun"]), env.project)
    plist = env.home / "Library" / "LaunchAgents" / "com.stepper.schedule.0badc0de.plist"
    assert result == {"backend": "launchd", "path": str(plist)}
    data = plistlib.loads(plist.read_bytes())
    assert data["Label"] == "com.stepper.schedule.0badc0de"
    assert data["ProgramArguments"] == [sys.executable, "-m", "stepper", "schedule", "fire", "0badc0de"]
    assert data["EnvironmentVariables"]["STEPPER_HOME"] == str(env.project)
    assert data["EnvironmentVariables"]["PYTHONPATH"] == str(project.PACKAGE_ROOT.parent)
    assert data["WorkingDirectory"] == str(env.project)
    log = str(env.project / "schedules" / "0badc0de.log")
    assert data["StandardOutPath"] == data["StandardErrorPath"] == log
    assert data["StartCalendarInterval"] == [{"Weekday": 1, "Hour": 9, "Minute": 0},
                                              {"Weekday": 0, "Hour": 9, "Minute": 0}]
    label = f"gui/{os.getuid()}/com.stepper.schedule.0badc0de"
    assert [c["argv"] for c in _calls(env, "launchctl")] == [
        ["bootout", label], ["bootstrap", f"gui/{os.getuid()}", str(plist)]]
    backend.uninstall("0badc0de", env.project)
    assert not plist.exists()
    assert _calls(env, "launchctl")[-1]["argv"] == ["bootout", label]


def test_launchd_daily_and_every_intervals(env):
    from stepper.schedules import os_jobs
    backend = os_jobs.backend_for("Darwin")
    plist = env.home / "Library" / "LaunchAgents" / "com.stepper.schedule.0badc0de.plist"
    backend.install(_entry(), env.project)
    assert plistlib.loads(plist.read_bytes())["StartCalendarInterval"] == {"Hour": 9, "Minute": 0}
    backend.install(_entry(kind="every", every_hours=12, at="00:15"), env.project)
    assert plistlib.loads(plist.read_bytes())["StartCalendarInterval"] == [
        {"Hour": 0, "Minute": 15}, {"Hour": 12, "Minute": 15}]


# ── schtasks ─────────────────────────────────────────────────────────────────

_NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


def test_schtasks_install_and_uninstall(env, monkeypatch):
    monkeypatch.setattr(project, "is_source_checkout", lambda: True)
    from stepper.schedules import os_jobs
    backend = os_jobs.backend_for("Windows")
    entry = _entry(kind="every", every_hours=6, at="00:15")
    result = backend.install(entry, env.project)
    xml, cmd = (env.project / "schedules" / "0badc0de.xml"), (env.project / "schedules" / "0badc0de.cmd")
    assert result == {"backend": "schtasks", "path": "\\Stepper\\0badc0de"}
    assert xml.read_bytes()[:2] in (b"\xff\xfe", b"\xfe\xff")
    root = ET.fromstring(xml.read_bytes())  # nosec B314 - parses XML the code under test wrote to tmp_path
    assert root.find(".//t:StartWhenAvailable", _NS).text.lower() == "true"
    trigger = root.find(".//t:CalendarTrigger", _NS)
    assert trigger.find("t:Repetition/t:Interval", _NS).text == "PT6H"
    assert trigger.find("t:Repetition/t:Duration", _NS).text == "PT18H"
    assert trigger.find("t:StartBoundary", _NS).text.endswith("T00:15:00")
    assert trigger.find("t:ScheduleByDay", _NS) is not None
    assert root.find(".//t:Exec/t:Command", _NS).text == str(cmd)
    text = cmd.read_text()
    assert f'set "STEPPER_HOME={env.project}"' in text
    assert "PYTHONPATH" in text and "cd /d" in text and "schedule fire 0badc0de" in text
    assert [c["argv"] for c in _calls(env, "schtasks")] == [
        ["/Create", "/XML", str(xml), "/TN", "\\Stepper\\0badc0de", "/F"]]
    backend.uninstall("0badc0de", env.project)
    assert not xml.exists() and not cmd.exists()
    assert _calls(env, "schtasks")[-1]["argv"] == ["/Delete", "/TN", "\\Stepper\\0badc0de", "/F"]


def test_schtasks_uninstall_treats_a_task_already_gone_as_removed(env):
    from stepper.schedules import os_jobs
    backend = os_jobs.backend_for("Windows")
    backend.install(_entry(), env.project)
    (env.fake / "schtasks.fail_delete").write_text("")
    backend.uninstall("0badc0de", env.project)
    assert not (env.project / "schedules" / "0badc0de.xml").exists()
    assert not (env.project / "schedules" / "0badc0de.cmd").exists()
    assert [c["argv"][0] for c in _calls(env, "schtasks")][-2:] == ["/Delete", "/Query"]


def test_schtasks_uninstall_still_fails_when_the_task_is_still_there(env):
    from stepper.schedules import os_jobs
    backend = os_jobs.backend_for("Windows")
    backend.install(_entry(), env.project)
    (env.fake / "schtasks.fail_delete").write_text("")
    (env.fake / "schtasks.task_present").write_text("")
    with pytest.raises(os_jobs.JobError, match="still there"):
        backend.uninstall("0badc0de", env.project)
    assert (env.project / "schedules" / "0badc0de.cmd").exists()


def test_cron_install_and_uninstall_wait_for_the_stores_lock(env, monkeypatch):
    from stepper.engine.reporter import run_lock
    from stepper.schedules import os_jobs, store
    monkeypatch.setattr(store, "LOCK_WAIT_S", 0.2)
    backend = os_jobs.backend_for("Linux")
    held = run_lock.hold(env.project / "schedules.lock")
    try:
        with pytest.raises(os_jobs.JobError, match="cannot lock"):
            backend.install(_entry(), env.project)
        with pytest.raises(os_jobs.JobError, match="cannot lock"):
            backend.uninstall("0badc0de", env.project)
    finally:
        run_lock.release(held)
    assert _calls(env, "crontab") == []
    backend.install(_entry(), env.project)
    assert b"stepper-schedule:0badc0de" in _table(env)


def test_schtasks_weekly_trigger(env):
    from stepper.schedules import os_jobs
    os_jobs.backend_for("Windows").install(_entry(kind="weekly", days=["mon", "sun"]), env.project)
    root = ET.fromstring((env.project / "schedules" / "0badc0de.xml").read_bytes())  # nosec B314 - parses XML the code under test wrote to tmp_path
    days = root.find(".//t:ScheduleByWeek/t:DaysOfWeek", _NS)
    assert [d.tag.split("}")[1] for d in days] == ["Monday", "Sunday"]
    assert root.find(".//t:Repetition", _NS) is None


# ── refusals ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("system", ["Linux", "Darwin", "Windows"])
@pytest.mark.parametrize("bad", ["a\nb", "a\rb"])
def test_newline_in_project_is_refused_everywhere(env, tmp_path, system, bad):
    from stepper.schedules import os_jobs
    with pytest.raises(os_jobs.JobError):
        os_jobs.backend_for(system).install(_entry(), tmp_path / bad)
    assert _calls(env, "crontab") == [] and _calls(env, "launchctl") == [] and _calls(env, "schtasks") == []
    assert not (env.home / "Library").exists() and not (tmp_path / bad).exists()


@pytest.mark.parametrize("bad", ['q"q', "p%p", "b!b"])
def test_schtasks_refuses_cmd_metacharacters(env, tmp_path, bad):
    from stepper.schedules import os_jobs
    with pytest.raises(os_jobs.JobError):
        os_jobs.backend_for("Windows").install(_entry(), tmp_path / bad)
    assert not (tmp_path / bad).exists()


def test_python_path_with_newline_is_refused(env, monkeypatch):
    from stepper.schedules import os_jobs
    monkeypatch.setattr(sys, "executable", "/usr/bin/py\nthon")
    with pytest.raises(os_jobs.JobError):
        os_jobs.backend_for("Linux").install(_entry(), env.project)
    assert _calls(env, "crontab") == []


def test_bad_entry_or_id_is_refused(env):
    from stepper.schedules import os_jobs
    backend = os_jobs.backend_for("Linux")
    with pytest.raises(os_jobs.JobError):
        backend.install(_entry(id="x; rm -rf"), env.project)
    with pytest.raises(os_jobs.JobError):
        backend.install(_entry(kind="monthly"), env.project)
    with pytest.raises(os_jobs.JobError):
        backend.uninstall("../../etc", env.project)
    assert _calls(env, "crontab") == []
