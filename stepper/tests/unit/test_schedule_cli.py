"""`stepper schedule ...`: output, exit codes, fire. Fake crontab, temp HOME and project."""
import json
import os
import stat
import sys
from types import SimpleNamespace

import pytest

from stepper import cli
from stepper.bootstrap import project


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
    monkeypatch.setattr("platform.system", lambda: "Linux")
    return SimpleNamespace(project=folder, table=tmp_path / "table")


def run(capsys, *argv):
    code = cli.run_cli(SimpleNamespace(load_env=lambda: None), list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def add(capsys, *spec):
    code, out, err = run(capsys, "schedule", "add", "--flow", "db_smoke", *(spec or ("--daily", "09:00")))
    assert code == 0, err
    return out.split()[0]


def test_add_prints_id_next_run_and_job(env, capsys):
    code, out, _ = run(capsys, "schedule", "add", "--flow", "db_smoke", "--daily", "09:00")
    assert code == 0
    sid = out.split()[0]
    assert len(sid) == 8 and "Daily at 09:00" in out and "db_smoke" in out
    assert "09:00" in out.split("next", 1)[1] and "(cron)" in out
    assert f"schedule fire {sid}" in env.table.read_text()


@pytest.mark.parametrize("args, text", [
    (["--flow", "not_a_flow", "--daily", "09:00"], "error: no workflow named 'not_a_flow'"),
    (["--flow", "db_smoke", "--daily", "25:00"], "25:00"),
    (["--flow", "db_smoke", "--weekly", "mon,funday", "--at", "09:00"], "funday"),
    (["--flow", "db_smoke", "--every", "5"], "error: --every must be one of 1, 2, 3, 4, 6, 8, 12"),
    (["--flow", "db_smoke", "--weekly", "mon"], "--at"),
])
def test_refusals_exit_1_with_an_error_line_and_write_nothing(env, capsys, args, text):
    code, _, err = run(capsys, "schedule", "add", *args)
    assert code == 1 and text in err and err.startswith("error:")
    assert not (env.project / "schedules.json").exists() and not env.table.exists()


@pytest.mark.parametrize("spec", [
    [], ["--daily", "09:00", "--every", "6"],
    ["--daily", "09:00", "--weekly", "mon", "--at", "09:00"],
])
def test_two_kinds_or_none_is_a_usage_error(env, capsys, spec):
    with pytest.raises(SystemExit) as exc:
        run(capsys, "schedule", "add", "--flow", "db_smoke", *spec)
    assert exc.value.code == 2
    assert not env.table.exists()


def test_at_is_refused_with_daily(env, capsys):
    code, _, err = run(capsys, "schedule", "add", "--flow", "db_smoke", "--daily", "09:00",
                       "--at", "10:00")
    assert code == 1 and "--at" in err and not env.table.exists()


def test_several_flows_keep_their_order(env, capsys):
    code, out, _ = run(capsys, "schedule", "add", "--flow", "noop_smoke", "--flow", "db_smoke",
                       "--every", "6")
    assert code == 0
    saved = json.loads((env.project / "schedules.json").read_text())["schedules"][0]
    assert saved["flows"] == ["noop_smoke", "db_smoke"] and saved["at"] == "00:00"


def test_list_one_line_each_paused_and_json(env, capsys):
    a = add(capsys)
    b = add(capsys, "--weekly", "mon", "--at", "07:30")
    run(capsys, "schedule", "pause", b)
    code, out, _ = run(capsys, "schedule", "list")
    lines = {sid: [l for l in out.splitlines() if sid in l] for sid in (a, b)}
    assert code == 0 and len(lines[a]) == 1 and len(lines[b]) == 1
    assert "paused" not in lines[a][0] and "paused" in lines[b][0]
    assert "Not run yet" in lines[a][0] or "not run" in lines[a][0].lower()
    code, out, _ = run(capsys, "schedule", "list", "--json")
    assert [s["id"] for s in json.loads(out)["schedules"]] == [a, b]


def test_pause_resume_remove_and_unknown_ids(env, capsys):
    sid = add(capsys)
    assert run(capsys, "schedule", "pause", sid)[0] == 0
    assert "stepper-schedule" not in env.table.read_text()
    assert run(capsys, "schedule", "resume", sid)[0] == 0
    assert f"stepper-schedule:{sid}" in env.table.read_text()
    assert run(capsys, "schedule", "remove", sid)[0] == 0
    assert "stepper-schedule" not in env.table.read_text()
    for verb in ("pause", "resume", "remove", "run-now"):
        code, _, err = run(capsys, "schedule", verb, "deadbeef")
        assert code == 1 and "error: no schedule 'deadbeef'" in err


def test_run_now_makes_a_report_prints_one_line_and_records(env, capsys):
    sid = add(capsys)
    code, out, _ = run(capsys, "schedule", "run-now", sid)
    assert code == 0
    (line,) = [l for l in out.splitlines() if l.startswith("db_smoke ")]
    _, run_id, status = line.split()
    assert status == "passed" and (env.project / "reports" / run_id / "summary.json").is_file()
    last = json.loads((env.project / "schedules" / f"{sid}.last.json").read_text())
    assert last["status"] == "passed" and last["runs"][0]["run_id"] == run_id


def test_run_now_exits_1_when_a_flow_is_gone(env, capsys):
    sid = add(capsys)
    from stepper.schedules import store
    entries = store.load(env.project)
    entries[0]["flows"] = ["gone_flow"]
    store.edit(env.project, lambda _old: entries)
    code, out, _ = run(capsys, "schedule", "run-now", sid)
    assert code == 1 and "gone_flow" in out and "failed" in out


def test_fire_on_a_paused_schedule_runs_nothing(env, capsys):
    sid = add(capsys)
    run(capsys, "schedule", "pause", sid)
    code, out, err = run(capsys, "schedule", "fire", sid)
    assert code == 0 and out.strip() == f"schedule {sid} is paused; nothing ran" and err == ""
    assert not list((env.project / "reports").glob("*_db_smoke_*"))
    assert not (env.project / "schedules" / f"{sid}.last.json").exists()


def test_fire_runs_like_run_now_and_writes_only_the_last_result(env, capsys):
    sid = add(capsys)
    before = (env.project / "schedules.json").read_bytes()
    names = set(os.listdir(env.project / "schedules")) if (env.project / "schedules").is_dir() else set()
    code, out, _ = run(capsys, "schedule", "fire", sid)
    assert code == 0 and "db_smoke" in out and "passed" in out
    assert (env.project / "schedules.json").read_bytes() == before
    assert set(os.listdir(env.project / "schedules")) - names == {f"{sid}.last.json"}


def test_fire_for_an_unknown_id_names_the_job_to_remove(env, capsys):
    code, out, err = run(capsys, "schedule", "fire", "0badc0de")
    assert code == 1 and out == ""
    assert err.startswith("error: no schedule '0badc0de'; remove its OS job with")
    assert "0badc0de" in err.split("with", 1)[1]


def test_help_lists_every_subcommand(env, capsys):
    with pytest.raises(SystemExit):
        run(capsys, "schedule", "--help")
    out = capsys.readouterr().out
    for word in ("list", "add", "remove", "pause", "resume", "run-now", "fire"):
        assert word in out


def test_no_project_is_refused(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("STEPPER_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(project, "is_source_checkout", lambda: False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    code, _, err = run(capsys, "schedule", "list")
    assert code == 1 and err.startswith("error:")
