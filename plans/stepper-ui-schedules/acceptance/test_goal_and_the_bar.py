"""Goal and the bar: the four runnable items of the bar (the fifth is the suite itself)."""
import json
import plistlib
import re

from conftest import ID_RE, RUN_A, cli, make_run, post


# 1. `python3 -m stepper schedule add --flow db_smoke --daily 09:00` exits 0,
# `<STEPPER_HOME>/schedules.json` holds one schedule for `db_smoke` at `09:00`, and the
# fake crontab received a table holding a line that starts `0 9 * * *` and runs
# `schedule fire <id>`.
def test_bar_1_cron(env):
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--daily", "09:00")
    assert p.returncode == 0, p.out
    data = json.loads(env.schedules_json.read_text())
    entries = data["schedules"] if isinstance(data, dict) else data
    assert len(entries) == 1
    assert entries[0]["flows"] == ["db_smoke"] and entries[0]["at"] == "09:00"
    sid = entries[0]["id"]
    assert re.fullmatch(r"[0-9a-f]{8}", sid)
    lines = [l for l in env.table.read_text().splitlines() if l.startswith("0 9 * * *")]
    assert len(lines) == 1 and f"schedule fire {sid}" in lines[0]


# The same with `platform.system()` patched to `Darwin` (and a fake `launchctl` on `PATH`)
# writes `~/Library/LaunchAgents/com.stepper.schedule.<id>.plist` under the temp `HOME`.
def test_bar_1_launchd(env):
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--daily", "09:00", shim_system="Darwin")
    assert p.returncode == 0, p.out
    sid = ID_RE.search(p.out).group(0)
    plist = env.home / "Library" / "LaunchAgents" / f"com.stepper.schedule.{sid}.plist"
    assert plistlib.loads(plist.read_bytes())["ProgramArguments"][-1] == sid
    assert (env.logs / "launchctl.log").is_file()
    assert not env.table.exists()


# 2. `schedule run-now <id>` exits 0 and a new `reports/<date>_<time>_db_smoke_NNN/` folder
# appears, listed by `stepper runs`.
def test_bar_2_run_now_makes_a_report_listed_by_runs(env):
    p = cli(env, "schedule", "add", "--flow", "db_smoke", "--daily", "09:00")
    sid = ID_RE.search(p.out).group(0)
    assert not list(env.reports.glob("*_db_smoke_*"))
    p = cli(env, "schedule", "run-now", sid)
    assert p.returncode == 0, p.out
    (run,) = list(env.reports.glob("*_db_smoke_*"))
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_db_smoke_\d{3}", run.name)
    runs = cli(env, "runs")
    assert runs.returncode == 0 and run.name in runs.out


# 3. `GET /schedules` on the UI lists that schedule with its next run time.
def test_bar_3_schedules_page_lists_it_with_the_next_run(env, ui):
    from stepper import agent_api
    s = agent_api.add_schedule(["db_smoke"], "daily", at="09:00")["schedule"]
    r = ui.get("/schedules")
    assert r.status_code == 200
    assert "db_smoke" in r.text and "Daily at 09:00" in r.text
    assert s["next_run"].replace("T", " ")[:16] in r.text


# 4. `POST /reports/delete` with the run id and `confirm=yes` redirects to `/reports`, the
# run folder is gone, and `GET /reports` no longer lists it.
def test_bar_4_confirmed_delete(env, ui):
    run = make_run(env.proj, RUN_A)
    assert RUN_A in ui.get("/reports").text
    r = post(ui, "/reports/delete", {"run": RUN_A, "confirm": "yes"})
    assert r.status_code == 303 and r.headers["location"] == "/reports"
    assert not run.exists()
    assert RUN_A not in ui.get("/reports").text
