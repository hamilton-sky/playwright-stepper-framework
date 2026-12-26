"""
The UI's run queue: at most N runs at once, the rest wait, Stop ends one.

Most cases use a fake `start`/`find` and fake process objects whose `poll()` the
test controls. Stop on a running job uses a real `sleep` child in its own
session; one case starts a real `noop_smoke`.
"""
from __future__ import annotations

import subprocess  # nosec B404 - the test starts a harmless sleeping child of its own
import sys
import time
from pathlib import Path

import pytest

from stepper import run_process
from stepper.bootstrap import project
from stepper.ui.runs import QueueFull, RunQueue


class FakeProc:
    def __init__(self):
        self.code = None
        self.pid = 0

    def poll(self):
        return self.code

    def finish(self, code=0):
        self.code = code


class Starter:
    """A `start` that hands out FakeProcs and writes each one's output file."""

    def __init__(self, tmp_path, output="", refuse=None):
        self.tmp_path, self.output, self.refuse = tmp_path, output, refuse
        self.calls, self.procs, self.paths = [], [], []

    def __call__(self, name, **kwargs):
        self.calls.append(name)
        if self.refuse:
            return {"started": False, "error": self.refuse}
        proc = FakeProc()
        path = self.tmp_path / f"{name}-{len(self.calls)}.log"
        path.write_text(self.output, encoding="utf-8")
        self.procs.append(proc)
        self.paths.append(path)
        return {"started": True, "flow": name, "tag": f"tag{len(self.calls)}",
                "process": proc, "output_path": str(path)}


def no_run(name, tag, **kwargs):
    return None


def states(queue):
    return [j["state"] for j in queue.snapshot()]


def test_five_jobs_with_three_slots_start_three_and_the_fourth_follows_an_end(tmp_path):
    starter = Starter(tmp_path)
    queue = RunQueue(3, start=starter, find=lambda n, t, **kw: f"run-{t}")
    queue.submit([f"flow_{i}" for i in range(5)])
    queue.tick()
    assert starter.calls == ["flow_0", "flow_1", "flow_2"]
    assert states(queue) == ["running"] * 3 + ["queued"] * 2
    queue.tick()
    assert len(starter.calls) == 3
    starter.procs[0].finish()
    queue.tick()
    assert starter.calls[3] == "flow_3" and len(starter.calls) == 4
    assert queue.snapshot()[0]["run_id"] == "run-tag1"


def test_a_start_that_is_refused_ends_not_started_with_its_error(tmp_path):
    queue = RunQueue(start=Starter(tmp_path, refuse="no workflow named 'flow_a'"), find=no_run)
    queue.submit(["flow_a"])
    queue.tick()
    job = queue.snapshot()[0]
    assert job["state"] == "not_started" and job["error"] == "no workflow named 'flow_a'"
    assert queue.active() is False


def test_a_start_that_raises_is_not_started_and_the_rest_still_start(tmp_path):
    good = Starter(tmp_path)

    def start(name, **kwargs):
        if name == "flow_a":
            raise OSError("boom")
        return good(name, **kwargs)

    queue = RunQueue(start=start, find=no_run)
    queue.submit(["flow_a", "flow_b"])
    queue.tick()
    assert states(queue) == ["not_started", "running"]
    assert "boom" in queue.snapshot()[0]["error"]


def test_a_process_that_ends_with_no_run_folder_is_not_started_with_the_output_tail(tmp_path):
    output = "\n".join(f"line {i}" for i in range(100))
    starter = Starter(tmp_path, output=output)
    queue = RunQueue(start=starter, find=no_run)
    queue.submit(["flow_a"])
    queue.tick()
    starter.procs[0].finish(2)
    queue.tick()
    job = queue.snapshot()[0]
    assert job["state"] == "not_started" and job["run_id"] is None
    assert job["error"].splitlines() == [f"line {i}" for i in range(70, 100)]
    assert not starter.paths[0].exists(), "the output file is deleted"


def test_a_finished_run_takes_the_status_read_run_reports(tmp_path, monkeypatch):
    from stepper import agent_api
    monkeypatch.setattr(agent_api, "read_run", lambda run_id, **kw: {"status": "failed"})
    starter = Starter(tmp_path)
    queue = RunQueue(start=starter, find=lambda n, t, **kw: "20250101_000000_flow_a")
    queue.submit(["flow_a"])
    queue.tick()
    queue.tick()
    assert queue.snapshot()[0]["run_id"] == "20250101_000000_flow_a"
    starter.procs[0].finish(1)
    queue.tick()
    assert states(queue) == ["failed"] and not starter.paths[0].exists()


def test_stop_on_a_queued_job_means_it_never_starts(tmp_path):
    starter = Starter(tmp_path)
    queue = RunQueue(1, start=starter, find=no_run)
    queue.submit(["flow_a", "flow_b"])
    queue.tick()
    queued = queue.snapshot()[1]["job_id"]
    assert queue.stop(queued) is True
    starter.procs[0].finish()
    queue.tick()
    assert starter.calls == ["flow_a"] and states(queue)[1] == "stopped"
    assert queue.stop(queued) is False, "a finished job answers False"


def test_stop_on_an_unknown_id_answers_false(tmp_path):
    queue = RunQueue(start=Starter(tmp_path), find=no_run)
    assert queue.stop("nope") is False


def test_stop_on_a_running_job_ends_the_process_and_marks_it_stopped(tmp_path):
    out = tmp_path / "sleep.log"
    child = []

    def start(name, **kwargs):
        child.append(subprocess.Popen(  # nosec B603 - our own interpreter and a fixed script
            [sys.executable, "-c", "import time; time.sleep(120)"],
            stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT, start_new_session=True))
        out.write_text("", encoding="utf-8")
        return {"started": True, "flow": name, "tag": "t", "process": child[0],
                "output_path": str(out)}

    queue = RunQueue(start=start, find=lambda n, t, **kw: "20250101_000000_flow_a")
    try:
        queue.submit(["flow_a"])
        queue.tick()
        assert child[0].poll() is None
        assert queue.stop(queue.snapshot()[0]["job_id"]) is True
        assert child[0].poll() is not None, "the process is gone"
        job = queue.snapshot()[0]
        assert job["state"] == "stopped" and job["run_id"] == "20250101_000000_flow_a"
        assert queue.active() is False and not out.exists()
        queue.tick()
        assert states(queue) == ["stopped"]
    finally:
        for p in child:
            if p.poll() is None:
                p.kill()
            p.wait()


def test_stop_lets_a_run_close_by_itself(tmp_path):
    """The run is asked first, also on Windows, so its report can say that it was stopped."""
    code = "import sys; sys.stdin.read(1); open(sys.argv[1], 'w').close()"
    ready = ""
    if sys.platform != "win32":
        ready = "import signal; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
    closed, out = tmp_path / "closed", tmp_path / "out.log"

    def start(name, **kwargs):
        import os
        with open(out, "wb") as stdout:
            process = run_process.start([sys.executable, "-c", ready + "print('ready', flush=True); " + code, str(closed)],
                                        cwd=str(tmp_path), env=dict(os.environ), stdout=stdout)
        while b"ready" not in out.read_bytes():
            assert process.poll() is None
            time.sleep(0.02)
        return {"started": True, "flow": name, "tag": "t", "process": process,
                "output_path": str(out)}

    queue = RunQueue(start=start, find=lambda n, t, **kw: "20250101_000000_flow_a")
    queue.submit(["flow_a"])
    queue.tick()
    assert queue.stop(queue.snapshot()[0]["job_id"]) is True
    assert closed.exists() and states(queue) == ["stopped"]


def test_a_malformed_name_raises_and_queues_nothing(tmp_path):
    queue = RunQueue(start=Starter(tmp_path), find=no_run)
    with pytest.raises(ValueError):
        queue.submit(["flow_a", "../x"])
    with pytest.raises(ValueError):
        queue.submit(["../x"])
    assert queue.snapshot() == []


def test_past_max_queued_raises_queue_full_and_queues_nothing(tmp_path):
    queue = RunQueue(1, start=Starter(tmp_path), find=no_run, max_queued=50)
    queue.submit([f"flow_{i:02d}" for i in range(20)])
    queue.submit([f"flow_{i:02d}" for i in range(20, 40)])
    with pytest.raises(QueueFull):
        queue.submit([f"flow_{i:02d}" for i in range(40, 51)])
    assert len(queue.snapshot()) == 40
    queue.submit([f"flow_{i:02d}" for i in range(40, 50)])
    with pytest.raises(QueueFull):
        queue.submit(["flow_x"])


@pytest.mark.parametrize("bad", [0, 9, -1])
def test_max_parallel_outside_one_to_eight_is_refused(bad):
    with pytest.raises(ValueError):
        RunQueue(max_parallel=bad)


def test_snapshot_shows_only_the_public_fields_and_keeps_the_newest_finished(tmp_path):
    starter = Starter(tmp_path)
    queue = RunQueue(8, start=starter, find=no_run)
    for batch in range(8):
        queue.submit([f"flow_{batch}{i}" for i in range(8)])
        queue.tick()
        for proc in starter.procs:
            proc.finish(1)
        queue.tick()
    jobs = queue.snapshot()
    assert len(jobs) == 50 and jobs[-1]["flow"] == "flow_77"
    assert set(jobs[0]) == {"job_id", "flow", "size", "state", "run_id", "error", "started_at", "ended_at"}


def test_job_ids_are_sixteen_hex_digits_and_distinct(tmp_path):
    queue = RunQueue(start=Starter(tmp_path), find=no_run)
    ids = [j["job_id"] for j in queue.submit(["flow_a", "flow_b"])]
    assert len(set(ids)) == 2 and all(len(i) == 16 and int(i, 16) >= 0 for i in ids)


def test_shutdown_stops_queued_and_fake_running_jobs(tmp_path):
    starter = Starter(tmp_path)
    queue = RunQueue(1, start=starter, find=no_run)
    queue.submit(["flow_a", "flow_b"])
    queue.shutdown()
    assert states(queue) == ["stopped", "stopped"] and queue.active() is False


def test_a_real_noop_smoke_ends_passed_with_a_run_id(tmp_path, monkeypatch):
    folder, _ = project.init_project(tmp_path / "proj")
    monkeypatch.setenv(project.ENV_VAR, str(folder))
    queue = RunQueue()
    try:
        queue.submit(["noop_smoke"])
        end = time.monotonic() + 120
        while queue.active() and time.monotonic() < end:
            queue.tick()
            time.sleep(0.2)
        job = queue.snapshot()[0]
        assert job["state"] == "passed", job
        assert job["run_id"] and (Path(folder) / "reports" / job["run_id"]).is_dir()
    finally:
        queue.shutdown()


def test_a_trailing_newline_is_not_a_flow_name(tmp_path):
    queue = RunQueue(start=Starter(tmp_path), find=no_run)
    with pytest.raises(ValueError):
        queue.submit(["flow_a\n"])
    assert queue.snapshot() == []


def test_a_run_folder_that_cannot_be_read_ends_that_job_and_the_queue_goes_on(tmp_path, monkeypatch):
    from stepper import agent_api

    def broken(run_id, **kw):
        raise AttributeError("'list' object has no attribute 'get'")

    monkeypatch.setattr(agent_api, "read_run", broken)
    starter = Starter(tmp_path)
    queue = RunQueue(1, start=starter, find=lambda n, t, **kw: "20250101_000000_flow_a")
    queue.submit(["flow_a", "flow_b"])
    queue.tick()
    queue.tick()
    starter.procs[0].finish(0)
    queue.tick()
    first, second = queue.snapshot()
    assert first["state"] == "incomplete" and "no attribute" in first["error"]
    assert not starter.paths[0].exists()
    queue.tick()
    assert starter.calls == ["flow_a", "flow_b"] and second["state"] in ("queued", "running")


def test_a_find_that_raises_ends_that_job_not_started(tmp_path):
    def broken(name, tag, **kwargs):
        raise OSError("disk gone")

    starter = Starter(tmp_path)
    queue = RunQueue(1, start=starter, find=broken)
    queue.submit(["flow_a"])
    queue.tick()
    starter.procs[0].finish(1)
    queue.tick()
    job = queue.snapshot()[0]
    assert job["state"] == "not_started" and "disk gone" in job["error"]


def test_stop_on_a_process_that_already_ended_leaves_its_real_status_to_the_tick(tmp_path, monkeypatch):
    from stepper import agent_api
    monkeypatch.setattr(agent_api, "read_run", lambda run_id, **kw: {"status": "passed"})
    starter = Starter(tmp_path)
    queue = RunQueue(start=starter, find=lambda n, t, **kw: "20250101_000000_flow_a")
    job_id = queue.submit(["flow_a"])[0]["job_id"]
    queue.tick()
    starter.procs[0].finish(0)
    assert queue.stop(job_id) is False
    queue.tick()
    assert states(queue) == ["passed"]


def test_a_finished_run_leaves_live_after_the_linger_but_stays_in_the_queue(tmp_path, monkeypatch):
    """Live showed a failed run from minutes before on top of the one actually running."""
    from stepper.ui import runs

    clock = [1000.0]
    monkeypatch.setattr(runs.time, "monotonic", lambda: clock[0])
    starter = Starter(tmp_path)
    queue = RunQueue(start=starter, find=lambda n, t, **kw: None)
    queue.submit(["old"])
    queue.tick()
    starter.procs[0].finish(1)
    queue.tick()
    assert [j["flow"] for j in queue.live_snapshot()] == ["old"]     # just finished: still shown

    clock[0] += runs.LINGER_S + 1
    queue.submit(["new"])
    queue.tick()
    assert [j["flow"] for j in queue.live_snapshot()] == ["new"]
    assert [j["flow"] for j in queue.snapshot()] == ["old", "new"]


def test_a_running_job_stays_on_live_however_long_it_runs(tmp_path, monkeypatch):
    from stepper.ui import runs

    clock = [0.0]
    monkeypatch.setattr(runs.time, "monotonic", lambda: clock[0])
    queue = RunQueue(start=Starter(tmp_path), find=lambda n, t, **kw: None)
    queue.submit(["long"])
    queue.tick()
    clock[0] += 10 * runs.LINGER_S
    queue.tick()
    assert [j["state"] for j in queue.live_snapshot()] == ["running"]


def test_live_snapshot_numbers_the_queue_and_times_the_runs(tmp_path):
    queue = RunQueue(1, start=Starter(tmp_path), find=lambda n, t, **kw: None)
    queue.submit(["flow_a", "flow_b", "flow_c"])
    queue.tick()
    rows = queue.live_snapshot()
    assert [r["queue_pos"] for r in rows] == [None, 1, 2]
    assert rows[0]["started_at"] and rows[1]["started_at"] is None
    assert queue.max_parallel == 1


def test_sizes_of_one_flow_run_one_after_another_beside_other_flows(tmp_path):
    seen = []
    starter = Starter(tmp_path)

    def start(name, **kwargs):
        seen.append((name, kwargs.get("size"), kwargs.get("size_group"), kwargs.get("viewport")))
        return starter(name)

    queue = RunQueue(3, start=start, find=no_run)
    queue.submit(["flow_a"], {"flow_a": {"viewport": "800x600"}}, ("phone", "tablet"))
    queue.submit(["flow_b"])
    queue.tick()
    assert [s[:2] for s in seen] == [("flow_a", "phone"), ("flow_b", None)]
    starter.procs[0].finish()
    queue.tick()
    assert seen[2][:2] == ("flow_a", "tablet")
    assert seen[0][2] and seen[0][2] == seen[2][2] and seen[0][3] is None


def test_every_size_counts_against_the_queue_limit(tmp_path):
    queue = RunQueue(start=Starter(tmp_path), find=no_run, max_queued=2)
    with pytest.raises(QueueFull):
        queue.submit(["flow_a"], sizes=("phone", "tablet", "desktop"))
    assert queue.snapshot() == []
