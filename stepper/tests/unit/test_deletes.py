"""delete_run / delete_screenshot / delete_flow and `stepper delete`: temp project, no OS tools."""
import json
import re
import sys
from types import SimpleNamespace

import pytest

from stepper import agent_api, cli
from stepper.bootstrap import project
from stepper.engine.reporter import run_lock
from stepper.schedules import store

RUN_A = "2026-12-14_15-28-03_db_smoke_001"
RUN_B = "2026-12-14_16-00-00_sd_happy_path_001"
RUN_C = "2026-12-14_17-00-00_db_smoke_001"


@pytest.fixture
def env(tmp_path, monkeypatch):
    folder, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    return SimpleNamespace(tmp=tmp_path, proj=folder, reports=folder / "reports")


def make_run(env, run_id=RUN_A, shots=("step_01.png",)):
    run = env.reports / run_id
    (run / "screenshots").mkdir(parents=True)
    (run / "logs").mkdir()
    label = re.match(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_(.+)_\d{3}$", run_id).group(1)
    steps = [{"num": 1, "action": "noop_set", "description": "x", "status": "passed",
              "duration_ms": 1, "screenshots": list(shots), "error": ""}]
    (run / "results.json").write_text(json.dumps({"test_id": run_id, "steps": steps}))
    (run / "summary.json").write_text(json.dumps({
        "suite": label, "started_at": "2026-12-14T15:28:03", "total_steps": 1, "passed": 1,
        "failed": 0, "skipped": 0, "total_duration_ms": 1}))
    for s in shots:
        (run / "screenshots" / s).write_bytes(b"\x89PNG")
    (run / "logs" / "run.log").write_text("line\n")
    return run


def project_flow(name="my_noop_flow"):
    r = agent_api.save_flow({"steps": [{"action": "noop_set", "description": "store a count",
                                        "extra": {"key": "widgets", "value": 3}}]}, name, "noop")
    assert r.get("saved"), r
    from pathlib import Path
    return Path(r["path"])


def schedule(env, flows, sid="abcd1234", label=None):
    entry = {"id": sid, "kind": "daily", "at": "09:00", "flows": list(flows)}
    if label:
        entry["label"] = label
    store.edit(env.proj, lambda es: [*es, entry])


@pytest.fixture
def locked():
    held = []

    def hold(run):
        held.append(run_lock.hold(run / "run.lock"))
    yield hold
    for h in held:
        run_lock.release(h)


# ── delete_run ────────────────────────────────────────────────────────────────

def test_delete_run_removes_the_folder_with_screenshots_logs_and_videos(env):
    run = make_run(env)
    (run / "videos").mkdir()
    (run / "videos" / "v.webm").write_bytes(b"v")
    keep = make_run(env, RUN_C)
    answer = agent_api.delete_run(RUN_A)
    assert answer == {"deleted": True, "run_id": RUN_A}
    assert not run.exists() and keep.is_dir()


def test_a_held_lock_refuses_with_running(env, locked):
    run = make_run(env)
    locked(run)
    answer = agent_api.delete_run(RUN_A)
    assert answer["deleted"] is False and answer["code"] == "running"
    assert answer["error"] == f"run '{RUN_A}' is still running"
    assert run.is_dir()


def test_a_stale_lock_file_does_not_refuse(env):
    run = make_run(env)
    (run / "run.lock").write_text("")
    assert agent_api.delete_run(RUN_A)["deleted"] is True
    assert not run.exists()


@pytest.mark.parametrize("bad", ["../x", "/etc", "nope", "../" + RUN_A, RUN_A + "/x",
                                 RUN_A + "\n", "", "a" * 500, None, 5, ["x"], "..\\" + RUN_A])
def test_bad_run_ids_are_refused_and_nothing_goes(env, bad):
    run = make_run(env)
    answer = agent_api.delete_run(bad)
    assert answer["deleted"] is False and answer["code"] == "invalid" and answer["error"]
    assert run.is_dir()


def test_a_missing_run_is_not_found(env):
    answer = agent_api.delete_run(RUN_B)
    assert answer["deleted"] is False and answer["code"] == "not_found"


def test_a_symlinked_run_folder_is_refused(env):
    outside = env.tmp / "elsewhere"
    outside.mkdir()
    (outside / "precious.txt").write_text("keep")
    env.reports.mkdir(exist_ok=True)
    (env.reports / RUN_A).symlink_to(outside, target_is_directory=True)
    answer = agent_api.delete_run(RUN_A)
    assert answer["deleted"] is False and answer["error"]
    assert (outside / "precious.txt").is_file() and (env.reports / RUN_A).is_symlink()


def test_a_reports_folder_that_is_a_symlink_is_refused(env):
    holder = env.tmp / "holder"
    moved = holder / "reports"
    (moved / RUN_A).mkdir(parents=True)
    env.reports.rmdir()
    env.reports.symlink_to(moved, target_is_directory=True)
    answer = agent_api.delete_run(RUN_A)
    assert answer["deleted"] is False and answer["error"]
    assert (moved / RUN_A).is_dir()


def test_a_symlink_inside_a_run_leaves_its_target(env):
    run = make_run(env)
    target = env.tmp / "outside.txt"
    target.write_text("keep")
    (run / "logs" / "link.txt").symlink_to(target)
    outdir = env.tmp / "outdir"
    outdir.mkdir()
    (outdir / "f.txt").write_text("keep")
    (run / "linkdir").symlink_to(outdir, target_is_directory=True)
    assert agent_api.delete_run(RUN_A)["deleted"] is True
    assert not run.exists()
    assert target.read_text() == "keep" and (outdir / "f.txt").read_text() == "keep"


def test_no_project_is_an_answer_not_a_raise(monkeypatch, tmp_path):
    monkeypatch.delenv("STEPPER_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(project, "is_source_checkout", lambda: False)
    answer = agent_api.delete_run(RUN_A)
    assert answer["deleted"] is False and answer["error"]


# ── delete_screenshot ─────────────────────────────────────────────────────────

def test_delete_screenshot_removes_one_file_and_read_run_stops_listing_it(env):
    run = make_run(env, shots=("step_01.png", "step_02.png"))
    answer = agent_api.delete_screenshot(RUN_A, "step_01.png")
    assert answer == {"deleted": True, "run_id": RUN_A, "name": "step_01.png"}
    assert not (run / "screenshots" / "step_01.png").exists()
    assert (run / "screenshots" / "step_02.png").is_file()
    assert [s["name"] for s in agent_api.read_run(RUN_A)["screenshots"]] == ["step_02.png"]


@pytest.mark.parametrize("name", ["../results.json", "../../x.png", "sub/step_01.png",
                                  "..\\step_01.png", "step_01.txt", "step_01", "..", "",
                                  "a\0.png", None, 5, "/etc/x.png"])
def test_bad_screenshot_names_are_refused_and_nothing_goes(env, name):
    run = make_run(env)
    (run / "secret.png").write_bytes(b"x")
    answer = agent_api.delete_screenshot(RUN_A, name)
    assert answer["deleted"] is False and answer["code"] == "invalid" and answer["error"]
    assert (run / "screenshots" / "step_01.png").is_file() and (run / "secret.png").is_file()
    assert (run / "results.json").is_file()


def test_a_missing_screenshot_is_not_found(env):
    make_run(env)
    assert agent_api.delete_screenshot(RUN_A, "nothere.png")["code"] == "not_found"


def test_a_symlinked_screenshot_is_refused(env):
    run = make_run(env, shots=())
    target = env.tmp / "target.png"
    target.write_bytes(b"x")
    (run / "screenshots" / "link.png").symlink_to(target)
    answer = agent_api.delete_screenshot(RUN_A, "link.png")
    assert answer["deleted"] is False and answer["error"]
    assert target.is_file() and (run / "screenshots" / "link.png").is_symlink()


def test_a_symlinked_screenshots_folder_is_refused(env):
    run = make_run(env, shots=())
    (run / "screenshots").rmdir()
    other = env.tmp / "other_shots"
    other.mkdir()
    (other / "a.png").write_bytes(b"x")
    (run / "screenshots").symlink_to(other, target_is_directory=True)
    answer = agent_api.delete_screenshot(RUN_A, "a.png")
    assert answer["deleted"] is False and (other / "a.png").is_file()


def test_a_screenshot_of_a_running_run_is_refused(env, locked):
    run = make_run(env)
    locked(run)
    answer = agent_api.delete_screenshot(RUN_A, "step_01.png")
    assert answer["deleted"] is False and answer["code"] == "running"
    assert (run / "screenshots" / "step_01.png").is_file()


def test_screenshot_of_a_bad_or_missing_run(env):
    assert agent_api.delete_screenshot("../x", "a.png")["code"] == "invalid"
    assert agent_api.delete_screenshot(RUN_B, "a.png")["code"] == "not_found"


# ── delete_flow / list_flows ──────────────────────────────────────────────────

def test_list_flows_marks_own_and_an_unused_flow_is_removed(env):
    path = project_flow()
    rows = {r["name"]: r for r in agent_api.list_flows(check_ready=False)["flows"]}
    assert rows["my_noop_flow"]["own"] is True and rows["db_smoke"]["own"] is False
    answer = agent_api.delete_flow("my_noop_flow")
    assert answer == {"deleted": True, "name": "my_noop_flow", "path": str(path)}
    assert not path.exists()
    names = [r["name"] for r in agent_api.list_flows(check_ready=False)["flows"]]
    assert "my_noop_flow" not in names


def test_a_shipped_flow_is_refused(env):
    answer = agent_api.delete_flow("db_smoke")
    assert answer["deleted"] is False and answer["code"] == "shipped"
    assert answer["error"] == ("'db_smoke' ships with Stepper; only flows in your project "
                               "folder can be deleted")


def test_a_flow_used_by_a_schedule_is_refused_naming_each(env):
    path = project_flow()
    schedule(env, ["my_noop_flow"], "aaaaaaaa", "Nightly")
    schedule(env, ["db_smoke", "my_noop_flow"], "bbbbbbbb")
    answer = agent_api.delete_flow("my_noop_flow")
    assert answer["deleted"] is False and answer["code"] == "in_use"
    assert answer["schedules"] == ["aaaaaaaa", "bbbbbbbb"]
    assert "schedule aaaaaaaa (Nightly)" in answer["error"] and "bbbbbbbb" in answer["error"]
    assert "remove it from the schedule first" in answer["error"]
    assert path.is_file()


def test_a_flow_not_named_by_any_schedule_goes_though_others_exist(env):
    path = project_flow()
    schedule(env, ["db_smoke"])
    assert agent_api.delete_flow("my_noop_flow")["deleted"] is True
    assert not path.exists()


def test_an_unreadable_schedules_file_refuses_naming_it(env):
    path = project_flow()
    (env.proj / "schedules.json").write_text("{not json")
    answer = agent_api.delete_flow("my_noop_flow")
    assert answer["deleted"] is False and answer["code"] == "in_use"
    assert "schedules.json" in answer["error"]
    assert path.is_file()


def test_a_symlinked_project_flow_is_refused(env):
    real = project_flow()
    target = env.tmp / "outside_flow.json"
    target.write_text(real.read_text())
    real.unlink()
    real.symlink_to(target)
    answer = agent_api.delete_flow("my_noop_flow")
    assert answer["deleted"] is False and answer["error"]
    assert target.is_file() and real.is_symlink()


def test_flow_names_that_are_bad_or_missing(env):
    assert agent_api.delete_flow("Not A Name")["code"] == "invalid"
    assert agent_api.delete_flow("my_flow\n")["code"] == "invalid"
    missing = agent_api.delete_flow("no_such_flow")
    assert missing["code"] == "not_found" and missing["deleted"] is False


@pytest.mark.parametrize("junk", [None, 5, "", "a" * 500, ["x"], "../../x"])
def test_junk_never_raises(env, junk):
    for answer in (agent_api.delete_run(junk), agent_api.delete_screenshot(junk, junk),
                   agent_api.delete_flow(junk)):
        assert answer["deleted"] is False and answer["error"]


# ── the CLI ───────────────────────────────────────────────────────────────────

def run(capsys, *argv):
    code = cli.run_cli(SimpleNamespace(load_env=lambda: None), list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_yes_deletes_each_run_and_prints_a_line_each(env, capsys):
    a, b, keep = make_run(env), make_run(env, RUN_B), make_run(env, RUN_C)
    code, out, err = run(capsys, "delete", "run", RUN_A, RUN_B, "--yes")
    assert code == 0, err
    assert not a.exists() and not b.exists() and keep.is_dir()
    assert out.splitlines() == [f"deleted {RUN_A}", f"deleted {RUN_B}"]


def test_cli_screenshot_and_flow(env, capsys):
    run_dir = make_run(env, shots=("a.png", "b.png"))
    path = project_flow()
    code, out, _ = run(capsys, "delete", "screenshot", RUN_A, "a.png", "--yes")
    assert code == 0 and "deleted a.png" in out
    assert not (run_dir / "screenshots" / "a.png").exists()
    code, out, _ = run(capsys, "delete", "flow", "my_noop_flow", "--yes")
    assert code == 0 and "deleted my_noop_flow" in out and not path.exists()


def test_cli_without_yes_and_no_terminal_exits_1_and_deletes_nothing(env, capsys, monkeypatch):
    run_dir = make_run(env)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    code, out, err = run(capsys, "delete", "run", RUN_A)
    assert code == 1 and run_dir.is_dir()
    assert "error: pass --yes to delete without a prompt" in err and "deleted" not in out


@pytest.mark.parametrize("answer,gone", [("n", False), ("", False), ("y", True), ("yes", True),
                                         ("YES", True), ("maybe", False)])
def test_cli_at_a_terminal_asks_first(env, capsys, monkeypatch, answer, gone):
    run_dir = make_run(env)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True, raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True, raising=False)
    asked = []
    monkeypatch.setattr("builtins.input", lambda prompt="": (asked.append(prompt), answer)[1])
    code, out, err = run(capsys, "delete", "run", RUN_A)
    assert len(asked) == 1 and asked[0].startswith("Delete ") and asked[0].endswith("[y/N] ")
    assert "This cannot be undone." in asked[0]
    assert run_dir.exists() is (not gone)
    assert code == 0


def test_cli_multi_id_deletes_the_rest_and_exits_1(env, capsys, locked):
    a, c, live = make_run(env), make_run(env, RUN_C), make_run(env, RUN_B)
    locked(live)
    code, out, err = run(capsys, "delete", "run", RUN_A, "nope", RUN_B, RUN_C, "--yes")
    assert code == 1
    assert not a.exists() and not c.exists() and live.is_dir()
    assert f"error: run '{RUN_B}' is still running" in err
    assert "nope" in err
    assert f"deleted {RUN_A}" in out and f"deleted {RUN_C}" in out


def test_cli_refusals_exit_1_with_the_reason(env, capsys):
    code, _, err = run(capsys, "delete", "flow", "db_smoke", "--yes")
    assert code == 1 and "error: 'db_smoke' ships with Stepper" in err


def test_delete_is_a_known_command():
    assert "delete" in cli._COMMANDS
