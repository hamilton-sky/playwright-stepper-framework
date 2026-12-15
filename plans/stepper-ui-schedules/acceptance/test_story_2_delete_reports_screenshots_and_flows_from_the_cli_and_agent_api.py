"""Story 2: Delete reports, screenshots and flows from the CLI and agent API."""
import os
import subprocess
import sys

import pytest

from conftest import (RUN_A, RUN_B, RUN_C, REPO, add_cli, assert_refused, cli, make_run,
                      project_flow)


def api():
    from stepper import agent_api
    return agent_api


def _tty_run(env, args, answer):
    """Run the CLI with a real terminal on stdin/stdout and type `answer` at it."""
    import pty
    import select
    master, slave = pty.openpty()
    e = dict(os.environ)
    e["PYTHONPATH"] = str(REPO)
    proc = subprocess.Popen([sys.executable, "-m", "stepper", *args], stdin=slave, stdout=slave,
                            stderr=slave, env=e, cwd=str(env.tmp), close_fds=True)
    os.close(slave)
    out = b""
    sent = False
    import time
    deadline = time.time() + 120
    while time.time() < deadline:
        r, _, _ = select.select([master], [], [], 0.5)
        if r:
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
            if not sent and b"[y/N]" in out:
                os.write(master, answer.encode())
                sent = True
        elif proc.poll() is not None:
            break
    proc.wait(timeout=60)
    os.close(master)
    return proc.returncode, out.decode(errors="replace")


# `stepper delete run <run_id> [<run_id> ...] --yes` removes each run's whole folder and
# prints one line per id.
def test_delete_run_removes_each_folder_and_prints_a_line_per_id(env):
    a, b = make_run(env.proj, RUN_A), make_run(env.proj, RUN_B)
    keep = make_run(env.proj, RUN_C)
    (a / "videos").mkdir()
    (a / "videos" / "v.webm").write_bytes(b"v")
    p = cli(env, "delete", "run", RUN_A, RUN_B, "--yes")
    assert p.returncode == 0, p.out
    assert not a.exists() and not b.exists() and keep.is_dir()
    lines = p.stdout.splitlines()
    assert len([l for l in lines if RUN_A in l]) == 1
    assert len([l for l in lines if RUN_B in l]) == 1


# `stepper delete screenshot <run_id> <name>.png --yes` removes that one file; the run's
# report stays and no longer lists it.
def test_delete_screenshot_removes_one_file_and_the_report_stays(env):
    run = make_run(env.proj, RUN_A, shots=("step_01.png", "step_02.png"))
    p = cli(env, "delete", "screenshot", RUN_A, "step_01.png", "--yes")
    assert p.returncode == 0, p.out
    assert not (run / "screenshots" / "step_01.png").exists()
    assert (run / "screenshots" / "step_02.png").is_file()
    names = [s["name"] for s in api().read_run(RUN_A)["screenshots"]]
    assert names == ["step_02.png"]


# `stepper delete flow <name> --yes` removes the flow file from the project folder.
def test_delete_flow_removes_the_project_file(env):
    path = project_flow("my_noop_flow")
    assert path.is_file() and env.proj in path.parents
    p = cli(env, "delete", "flow", "my_noop_flow", "--yes")
    assert p.returncode == 0, p.out
    assert not path.exists()


# Without `--yes` at a terminal the command asks `Delete ...? [y/N]` and does nothing
# unless the answer is `y` or `yes`.
@pytest.mark.parametrize("answer,gone", [("n\n", False), ("\n", False), ("y\n", True), ("yes\n", True)])
def test_without_yes_at_a_terminal_it_asks(env, answer, gone):
    run = make_run(env.proj, RUN_A)
    code, out = _tty_run(env, ["delete", "run", RUN_A], answer)
    assert "Delete" in out and "[y/N]" in out, out
    assert run.exists() is (not gone)
    assert code == 0 or not gone


# without `--yes` and no terminal it exits 1 and deletes nothing.
def test_without_yes_and_no_terminal_it_refuses(env):
    run = make_run(env.proj, RUN_A)
    p = cli(env, "delete", "run", RUN_A, input="y\n")
    assert p.returncode == 1, p.out
    assert run.is_dir()
    p = cli(env, "delete", "run", RUN_A)
    assert p.returncode == 1, p.out
    assert run.is_dir()


# A run whose process is still running is refused: `error: run '<id>' is still running`.
def test_a_running_run_is_refused(env, running):
    run = running(RUN_A)
    p = cli(env, "delete", "run", RUN_A, "--yes")
    assert p.returncode == 1, p.out
    assert f"error: run '{RUN_A}' is still running" in p.out
    assert run.is_dir()


# The same for a screenshot of a running run.
def test_a_screenshot_of_a_running_run_is_refused(env, running):
    run = running(RUN_A)
    p = cli(env, "delete", "screenshot", RUN_A, "step_01.png", "--yes")
    assert p.returncode == 1, p.out
    assert f"error: run '{RUN_A}' is still running" in p.out
    assert (run / "screenshots" / "step_01.png").is_file()


# A run whose crash left run.lock behind (no live process) can be deleted.
def test_a_crashed_run_with_a_stale_lock_can_be_deleted(env):
    run = make_run(env.proj, RUN_A)
    (run / "run.lock").write_text("")
    p = cli(env, "delete", "run", RUN_A, "--yes")
    assert p.returncode == 0, p.out
    assert not run.exists()


# A flow that ships with Stepper is refused.
def test_a_shipped_flow_is_refused(env):
    p = cli(env, "delete", "flow", "db_smoke", "--yes")
    assert p.returncode == 1, p.out
    assert ("error: 'db_smoke' ships with Stepper; only flows in your project folder can be "
            "deleted") in p.out
    assert (REPO / "stepper" / "domains" / "db" / "workflows" / "db_smoke.json").is_file()


# A flow named by a schedule is refused, naming every such schedule.
def test_a_flow_used_by_schedules_is_refused_naming_each(env):
    path = project_flow("my_noop_flow")
    one = add_cli(env, "my_noop_flow", label="Nightly")
    two = add_cli(env, "db_smoke", "my_noop_flow", spec=("--daily", "10:00"), label="Morning")
    p = cli(env, "delete", "flow", "my_noop_flow", "--yes")
    assert p.returncode == 1, p.out
    assert f"error: 'my_noop_flow' is used by schedule {one} (Nightly)" in p.out
    assert f"{two} (Morning)" in p.out
    assert "remove it from the schedule first" in p.out
    assert path.is_file()


# A run id that is not a run folder name, a screenshot name with a `/`, `\` or `..`, or
# not ending `.png`, ... is refused, and nothing is deleted.
@pytest.mark.parametrize("bad", ["nope", "../" + RUN_A, "2026-12-14_15-28-03", RUN_A + "/x"])
def test_a_bad_run_id_is_refused(env, bad):
    run = make_run(env.proj, RUN_A)
    p = cli(env, "delete", "run", bad, "--yes")
    assert p.returncode == 1, p.out
    assert "error:" in p.out
    assert run.is_dir()


@pytest.mark.parametrize("name", ["sub/step_01.png", "..\\step_01.png", "../step_01.png",
                                  "step_01.txt", "step_01", ".."])
def test_a_bad_screenshot_name_is_refused(env, name):
    run = make_run(env.proj, RUN_A)
    (run / "secret.png").write_bytes(b"x")
    p = cli(env, "delete", "screenshot", RUN_A, name, "--yes")
    assert p.returncode == 1, p.out
    assert "error:" in p.out
    assert (run / "screenshots" / "step_01.png").is_file() and (run / "secret.png").is_file()


# a run folder or screenshot that is a symlink, or a path that resolves outside the
# project's `reports/` is refused, and nothing is deleted.
def test_a_symlinked_run_folder_is_refused(env):
    outside = env.tmp / "elsewhere"
    outside.mkdir()
    (outside / "precious.txt").write_text("keep")
    (env.reports / RUN_A).symlink_to(outside, target_is_directory=True)
    p = cli(env, "delete", "run", RUN_A, "--yes")
    assert p.returncode == 1, p.out
    assert (outside / "precious.txt").is_file()
    assert (env.reports / RUN_A).is_symlink()


def test_a_symlinked_screenshot_is_refused(env):
    run = make_run(env.proj, RUN_A, shots=())
    target = env.tmp / "target.png"
    target.write_bytes(b"x")
    (run / "screenshots" / "link.png").symlink_to(target)
    p = cli(env, "delete", "screenshot", RUN_A, "link.png", "--yes")
    assert p.returncode == 1, p.out
    assert target.is_file() and (run / "screenshots" / "link.png").is_symlink()


def test_a_reports_folder_that_resolves_elsewhere_is_refused(env):
    other = env.tmp / "other_reports"
    other.mkdir()
    make_run(env.tmp / "other_proj_holder", RUN_A)  # a run elsewhere
    moved = env.tmp / "other_proj_holder" / "reports"
    env.reports.rmdir()
    env.reports.symlink_to(moved, target_is_directory=True)
    p = cli(env, "delete", "run", RUN_A, "--yes")
    assert p.returncode == 1, p.out
    assert (moved / RUN_A).is_dir()


def test_a_symlinked_project_flow_is_refused(env):
    real = project_flow("my_noop_flow")
    target = env.tmp / "outside_flow.json"
    target.write_text(real.read_text())
    real.unlink()
    real.symlink_to(target)
    p = cli(env, "delete", "flow", "my_noop_flow", "--yes")
    assert p.returncode == 1, p.out
    assert target.is_file() and real.is_symlink()


# The agent API answers {"deleted": True, ...} or {"deleted": False, "error": ...} and
# never raises for any of these refusals.
def test_agent_api_answers_for_a_successful_delete(env):
    make_run(env.proj, RUN_A)
    make_run(env.proj, RUN_B)
    path = project_flow("my_noop_flow")
    r = api().delete_screenshot(RUN_A, "step_01.png")
    assert r["deleted"] is True and r["run_id"] == RUN_A and r["name"] == "step_01.png"
    r = api().delete_run(RUN_A)
    assert r == {"deleted": True, "run_id": RUN_A} or (r["deleted"] is True and r["run_id"] == RUN_A)
    r = api().delete_flow("my_noop_flow")
    assert r["deleted"] is True and r["name"] == "my_noop_flow" and r["path"] == str(path)


def test_agent_api_refusals_never_raise_and_carry_codes(env, running):
    make_run(env.proj, RUN_B)
    running(RUN_A)
    project_flow("my_noop_flow")
    sid = add_cli(env, "my_noop_flow", label="Nightly")
    a = api()
    r = a.delete_run(RUN_A)
    assert r["deleted"] is False and r["code"] == "running" and "running" in r["error"]
    r = a.delete_screenshot(RUN_A, "step_01.png")
    assert r["deleted"] is False and r["code"] == "running"
    r = a.delete_run("../etc")
    assert r["deleted"] is False and r["code"] == "invalid" and r["error"]
    r = a.delete_run("2026-01-01_00-00-00_missing_001")
    assert r["deleted"] is False and r["code"] == "not_found"
    r = a.delete_screenshot(RUN_B, "../results.json")
    assert r["deleted"] is False and r["code"] == "invalid"
    r = a.delete_screenshot(RUN_B, "nothere.png")
    assert r["deleted"] is False and r["code"] == "not_found"
    r = a.delete_flow("db_smoke")
    assert r["deleted"] is False and r["code"] == "shipped"
    r = a.delete_flow("my_noop_flow")
    assert r["deleted"] is False and r["code"] == "in_use" and r["schedules"] == [sid]
    r = a.delete_flow("Not A Name")
    assert r["deleted"] is False and r["code"] == "invalid"
    r = a.delete_flow("no_such_flow")
    assert r["deleted"] is False and r["code"] == "not_found"


@pytest.mark.parametrize("junk", [None, 5, "", "a" * 500, ["x"], "../../x"])
def test_agent_api_never_raises_for_junk_input(env, junk):
    a = api()
    for r in (a.delete_run(junk), a.delete_screenshot(junk, junk), a.delete_flow(junk)):
        assert r["deleted"] is False and r["error"]


def test_list_flows_marks_flows_in_the_project_as_own(env):
    project_flow("my_noop_flow")
    rows = {r["name"]: r for r in api().list_flows(check_ready=False)["flows"]}
    assert rows["my_noop_flow"]["own"] is True
    assert rows["db_smoke"]["own"] is False


# Each refused item in a multi-id `delete run` is reported; the others are still deleted;
# the exit code is 1 if any was refused.
def test_multi_id_delete_reports_each_refusal_and_deletes_the_rest(env, running):
    a = make_run(env.proj, RUN_A)
    c = make_run(env.proj, RUN_C)
    live = running(RUN_B)
    p = cli(env, "delete", "run", RUN_A, "nope", RUN_B, RUN_C, "--yes")
    assert p.returncode == 1, p.out
    assert not a.exists() and not c.exists() and live.is_dir()
    assert f"run '{RUN_B}' is still running" in p.out
    assert "nope" in p.out
    assert RUN_A in p.out and RUN_C in p.out
