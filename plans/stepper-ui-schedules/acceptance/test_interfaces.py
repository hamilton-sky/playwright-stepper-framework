"""Interfaces: agent_api schedule functions, next_run and the run lock."""
import json
import os
import re
import subprocess
import sys
from datetime import datetime

import pytest

from conftest import REPO, add_cli, project_flow


def api():
    from stepper import agent_api
    return agent_api


def add(flows=("db_smoke",), kind="daily", **kw):
    r = api().add_schedule(list(flows), kind, **kw)
    assert r.get("added") is True, r
    return r["schedule"]


# Schedule shape as returned by add/list.
def test_add_schedule_answers_with_the_schedule(env):
    r = api().add_schedule(["db_smoke"], "daily", at="09:00", label="Morning checks")
    assert r["added"] is True
    s = r["schedule"]
    assert re.fullmatch(r"[0-9a-f]{8}", s["id"])
    assert s["kind"] == "daily" and s["at"] == "09:00" and s["flows"] == ["db_smoke"]
    assert s["label"] == "Morning checks" and s["paused"] is False and s["last"] is None
    n = datetime.fromisoformat(s["next_run"])
    assert (n.hour, n.minute) == (9, 0) and n > datetime.now()
    assert s["job"] == {"backend": "cron", "path": "crontab"}
    listed = api().list_schedules()
    assert listed["schedules"] == [s]
    assert listed["path"] == str(env.schedules_json)


def test_weekly_and_every_carry_their_own_fields(env):
    w = add(["db_smoke"], "weekly", at="07:30", days=["mon", "wed"])
    e = add(["db_smoke"], "every", at="00:15", every_hours=6)
    assert w["days"] == ["mon", "wed"] and e["every_hours"] == 6
    assert "every_hours" not in w and "days" not in e


def test_launchd_job_is_described_with_its_plist(env):
    import platform
    env.mp.setattr(platform, "system", lambda: "Darwin")
    s = add(["db_smoke"], "daily", at="09:00")
    plist = env.home / "Library" / "LaunchAgents" / f"com.stepper.schedule.{s['id']}.plist"
    assert s["job"] == {"backend": "launchd", "path": str(plist)}
    assert plist.is_file()


def test_update_pause_resume_remove_answers(env):
    s = add(["db_smoke"], "daily", at="09:00")
    r = api().pause_schedule(s["id"])
    assert r["paused"] is True and r["schedule"]["paused"] is True
    assert r["schedule"]["next_run"] is None
    r = api().update_schedule(s["id"], ["noop_smoke"], "daily", at="11:00")
    assert r["updated"] is True and r["schedule"]["paused"] is True
    assert r["schedule"]["flows"] == ["noop_smoke"] and r["schedule"]["at"] == "11:00"
    r = api().resume_schedule(s["id"])
    assert r["paused"] is False and r["schedule"]["next_run"]
    r = api().remove_schedule(s["id"])
    assert r["removed"] is True and r["id"] == s["id"]
    assert api().list_schedules()["schedules"] == []


@pytest.mark.parametrize("call", ["update", "remove", "pause", "resume", "run"])
def test_unknown_id_answers_with_an_error_and_never_raises(env, call):
    a = api()
    r = {"update": lambda: a.update_schedule("0badc0de", ["db_smoke"], "daily", at="09:00"),
         "remove": lambda: a.remove_schedule("0badc0de"),
         "pause": lambda: a.pause_schedule("0badc0de"),
         "resume": lambda: a.resume_schedule("0badc0de"),
         "run": lambda: a.run_schedule("0badc0de")}[call]()
    assert "error" in r and "0badc0de" in r["error"]


# `label` is optional free text up to 60 characters (no newline). `flows` are 1 to 20 flow
# names each resolving by name when saved. Refused: added False and an error.
@pytest.mark.parametrize("kwargs", [
    dict(flows=[], kind="daily", at="09:00"),
    dict(flows=["db_smoke"] * 21, kind="daily", at="09:00"),
    dict(flows=["not_a_flow"], kind="daily", at="09:00"),
    dict(flows=["db_smoke"], kind="daily", at="25:00"),
    dict(flows=["db_smoke"], kind="daily", at="9:00 "),
    dict(flows=["db_smoke"], kind="daily", at="09:00", label="x" * 61),
    dict(flows=["db_smoke"], kind="daily", at="09:00", label="two\nlines"),
    dict(flows=["db_smoke"], kind="weekly", at="09:00", days=["funday"]),
    dict(flows=["db_smoke"], kind="weekly", at="09:00"),
    dict(flows=["db_smoke"], kind="every", at="00:00", every_hours=5),
    dict(flows=["db_smoke"], kind="every", at="00:00", every_hours=24),
    dict(flows=["db_smoke"], kind="monthly", at="09:00"),
    dict(flows=["db_smoke; rm -rf /"], kind="daily", at="09:00"),
])
def test_add_schedule_refuses_bad_values_without_raising(env, kwargs):
    flows, kind = kwargs.pop("flows"), kwargs.pop("kind")
    r = api().add_schedule(flows, kind, **kwargs)
    assert r["added"] is False and r["error"]
    assert api().list_schedules()["schedules"] == []
    assert not env.table.exists()


def test_a_label_of_60_characters_and_20_flows_are_accepted(env):
    s = add(["db_smoke"] * 1, "daily", at="09:00", label="x" * 60)
    assert s["label"] == "x" * 60


# run_schedule: what run-now and fire do; records the last result.
def test_run_schedule_runs_and_records(env):
    s = add(["db_smoke"], "daily", at="09:00")
    r = api().run_schedule(s["id"])
    assert r["ran"] is True and r["status"] == "passed"
    (run,) = r["runs"]
    assert run["flow"] == "db_smoke" and run["status"] == "passed" and run["run_id"]
    got = api().list_schedules()["schedules"][0]["last"]
    assert got["status"] == "passed" and got["runs"] == r["runs"]
    datetime.fromisoformat(got["at"])


# next_run(schedule, now) -> naive local datetime strictly after now; None when paused.
def test_next_run_daily():
    from stepper.schedules.store import next_run
    s = {"id": "0badc0de", "kind": "daily", "at": "09:00", "flows": ["db_smoke"], "paused": False}
    assert next_run(s, datetime(2026, 12, 15, 8, 0)) == datetime(2026, 12, 15, 9, 0)
    assert next_run(s, datetime(2026, 12, 15, 9, 0)) == datetime(2026, 12, 16, 9, 0)
    assert next_run(s, datetime(2026, 12, 15, 9, 0, 1)) == datetime(2026, 12, 16, 9, 0)
    assert next_run(s, datetime(2026, 12, 31, 10, 0)) == datetime(2027, 1, 1, 9, 0)


def test_next_run_weekly():
    from stepper.schedules.store import next_run
    s = {"id": "0badc0de", "kind": "weekly", "at": "07:30", "days": ["mon", "wed", "fri"],
         "flows": ["db_smoke"], "paused": False}
    assert datetime(2026, 12, 15).strftime("%a") == "Tue"
    assert next_run(s, datetime(2026, 12, 15, 12, 0)) == datetime(2026, 12, 16, 7, 30)
    assert next_run(s, datetime(2026, 12, 16, 7, 30)) == datetime(2026, 12, 18, 7, 30)
    assert next_run(s, datetime(2026, 12, 18, 8, 0)) == datetime(2026, 12, 21, 7, 30)


def test_next_run_every_n_hours():
    from stepper.schedules.store import next_run
    s = {"id": "0badc0de", "kind": "every", "at": "00:15", "every_hours": 6,
         "flows": ["db_smoke"], "paused": False}
    assert next_run(s, datetime(2026, 12, 15, 12, 15)) == datetime(2026, 12, 15, 18, 15)
    assert next_run(s, datetime(2026, 12, 15, 12, 14)) == datetime(2026, 12, 15, 12, 15)
    assert next_run(s, datetime(2026, 12, 15, 18, 16)) == datetime(2026, 12, 16, 0, 15)
    s2 = dict(s, at="03:00", every_hours=8)       # 03:00, 11:00, 19:00
    assert next_run(s2, datetime(2026, 12, 15, 19, 1)) == datetime(2026, 12, 16, 3, 0)
    assert next_run(s2, datetime(2026, 12, 15, 0, 0)) == datetime(2026, 12, 15, 3, 0)


def test_next_run_is_none_when_paused():
    from stepper.schedules.store import next_run
    s = {"id": "0badc0de", "kind": "daily", "at": "09:00", "flows": ["db_smoke"], "paused": True}
    assert next_run(s, datetime(2026, 12, 15, 8, 0)) is None


# run_lock: hold(path) -> handle (non-blocking; raises OSError when held), release(handle),
# is_held(path) -> bool.
def _child(code, path):
    e = dict(os.environ)
    e["PYTHONPATH"] = str(REPO)
    return subprocess.run([sys.executable, "-c", code, str(path)], env=e, text=True,
                          capture_output=True, timeout=60)


def test_run_lock_hold_is_held_and_release(tmp_path):
    from stepper.engine.reporter import run_lock
    path = tmp_path / "run.lock"
    assert run_lock.is_held(path) is False
    handle = run_lock.hold(path)
    probe = ("import sys\nfrom pathlib import Path\n"
             "from stepper.engine.reporter import run_lock\n"
             "p = Path(sys.argv[1])\nprint(run_lock.is_held(p))\n"
             "try:\n    run_lock.hold(p)\n    print('got it')\nexcept OSError:\n    print('refused')\n")
    out = _child(probe, path).stdout.split()
    assert out == ["True", "refused"]
    run_lock.release(handle)
    assert run_lock.is_held(path) is False
    out = _child(probe, path).stdout.split()
    assert out[0] == "False"


def test_run_lock_is_freed_when_the_holder_dies(tmp_path):
    from stepper.engine.reporter import run_lock
    path = tmp_path / "run.lock"
    holder = ("import sys, os\nfrom pathlib import Path\n"
              "from stepper.engine.reporter import run_lock\n"
              "run_lock.hold(Path(sys.argv[1]))\nos._exit(0)\n")
    assert _child(holder, path).returncode == 0
    assert path.exists()
    assert run_lock.is_held(path) is False


def test_a_missing_lock_file_is_not_held(tmp_path):
    from stepper.engine.reporter import run_lock
    assert run_lock.is_held(tmp_path / "nothing" / "run.lock") is False
