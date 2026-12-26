"""
Stopping a run: it starts no new step, closes what it opened and says it was stopped.

Real `stepper run` processes, with a site in the test's own project whose actions wait,
block or start a process. No browser: a sleeping child process stands in for one.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess  # nosec B404 - the tests start and stop our own CLI
import sys
import threading
import time
from pathlib import Path

import pytest

from stepper import agent_api, run_process
from stepper.bootstrap import project

posix_only = pytest.mark.skipif(os.name == "nt", reason="Windows cannot ask a process to end "
                                                        "with a signal; there it is by force")

SITE = '''
import asyncio, os, subprocess, sys, time
from pathlib import Path
from stepper.engine.glue.base_page_module import PageModule
from stepper.engine.interfaces import ActionStrategy, StepResult
from stepper.engine.params import Param

HERE = Path(os.environ["SLOW_NOTES"])

class Slow(PageModule):
    action_prefix = "slow"
    domain = "noop"

    class Note(ActionStrategy):
        """Leave a file that says this step ran."""
        action_name = "slow_note"
        params = (Param("name", "text", required=True, doc="The file."),)
        async def _execute(self, page, step, resolver, context, behaviour=None):
            (HERE / step.extra["name"]).write_text(str(os.getpid()))
            return StepResult(step=step, status="passed")

    class Wait(ActionStrategy):
        """Wait, leaving the event loop free."""
        action_name = "slow_wait"
        params = ()
        async def _execute(self, page, step, resolver, context, behaviour=None):
            (HERE / "waiting").write_text("")
            await asyncio.sleep(60)
            return StepResult(step=step, status="passed")

    class Stuck(ActionStrategy):
        """Block the whole process for a while."""
        action_name = "slow_stuck"
        params = (Param("seconds", "number", default=60, doc="How long."),)
        async def _execute(self, page, step, resolver, context, behaviour=None):
            (HERE / "waiting").write_text("")
            time.sleep(step.extra.get("seconds", 60))
            return StepResult(step=step, status="passed")

    class Child(ActionStrategy):
        """Start a process that outlives this one unless someone ends it."""
        action_name = "slow_child"
        params = ()
        async def _execute(self, page, step, resolver, context, behaviour=None):
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
            (HERE / "child").write_text(str(child.pid))
            return StepResult(step=step, status="passed")

    class Fail(ActionStrategy):
        """Fail, so that the runner waits and tries again."""
        action_name = "slow_fail"
        params = ()
        async def _execute(self, page, step, resolver, context, behaviour=None):
            with open(HERE / "tries", "a") as f:
                f.write("x")
            (HERE / "waiting").write_text("")
            return StepResult(step=step, status="failed", error="no")

    class Print(ActionStrategy):
        """Print 50 MB."""
        action_name = "slow_print"
        params = ()
        async def _execute(self, page, step, resolver, context, behaviour=None):
            for _ in range(50):
                sys.stdout.write(("y" * 1023 + "\\n") * 1024)
            return StepResult(step=step, status="passed")

    @classmethod
    def register(cls, registry):
        cls.register_actions(registry, cls.Note(), cls.Wait(), cls.Stuck(), cls.Child(),
                             cls.Fail(), cls.Print())

def register(registry, screenshots_dir=None):
    Slow.register(registry)
'''

NOTE_CLOSED = '''
import os
from pathlib import Path
from stepper.engine.session import NullSession
async def close(self):
    (Path(os.environ["SLOW_NOTES"]) / "closed").write_text("")
NullSession.close = close
'''

OPENS_SLOWLY = NOTE_CLOSED + '''
import asyncio
async def open_(self):
    (Path(os.environ["SLOW_NOTES"]) / "waiting").write_text("")
    await asyncio.sleep(60)
NullSession.open = open_
'''


def step(action, **extra):
    fields = {"retry": extra.pop("retry"), "retry_delay_ms": 60000} if "retry" in extra else {}
    return {"action": action, "description": action, "extra": extra, **fields}


FIRST, AFTER = step("slow_note", name="first"), step("slow_note", name="after")


class Home:
    def __init__(self, folder, notes, monkeypatch):
        self.folder, self.notes, self._patch = folder, notes, monkeypatch
        self.process = None

    def patch(self, code):
        folder = self.notes / "patches"
        folder.mkdir()
        (folder / "sitecustomize.py").write_text(code, encoding="utf-8")
        self._patch.setenv("PYTHONPATH", str(folder))

    def has(self, name) -> bool:
        return (self.notes / name).exists()

    def wait_for(self, name, seconds=60.0) -> None:
        end = time.monotonic() + seconds
        while not (self.has(name) and (name in ("waiting", "closed")
                                       or (self.notes / name).read_text())):
            assert time.monotonic() < end, f"{name} never came"
            if self.process is not None and self.process.poll() is not None:
                raise AssertionError(f"the run ended before {name}: {self.output()}")
            time.sleep(0.02)

    def start(self, *steps, **options) -> subprocess.Popen:
        """A `stepper run` as someone would start it from a terminal or a script."""
        flow = self.notes / "zz_slow.json"
        flow.write_text(json.dumps({"steps": steps}), encoding="utf-8")
        (cmd, env, cwd), err = agent_api._run_command(
            str(flow), agent_api._STEPPER_ROOT, variables=None, heal=0, viewport=None,
            show=False, heal_cache=True, env=None)
        assert err is None
        with open(self.notes / "output", "wb") as out:
            self.process = subprocess.Popen(  # nosec B603 - our own CLI, argv list
                cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out,
                stderr=subprocess.STDOUT, **{**run_process.own_group(), **options})
        return self.process

    def output(self) -> str:
        return (self.notes / "output").read_text(encoding="utf-8", errors="replace")[-2000:]

    def report(self) -> dict:
        (run,) = agent_api.list_runs()["runs"]
        return agent_api.read_run(run["run_id"])

    def finished(self) -> bool:
        return (Path(self.report()["report_dir"]) / "finished.json").exists()


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder, _ = project.init_project(tmp_path / "proj")
    site = folder / "sites" / "slow"
    site.mkdir(parents=True)
    (site / "__init__.py").write_text("")
    (site / "register.py").write_text(SITE, encoding="utf-8")
    notes = tmp_path / "notes"
    notes.mkdir()
    monkeypatch.setenv(project.ENV_VAR, str(folder))
    monkeypatch.setenv("SLOW_NOTES", str(notes))
    # Tests started from a background job ignore Ctrl-C, and so would every run they start.
    before = signal.getsignal(signal.SIGINT)
    if before is signal.SIG_IGN:
        signal.signal(signal.SIGINT, signal.default_int_handler)
    yield Home(folder, notes, monkeypatch)
    signal.signal(signal.SIGINT, before)
    if (notes / "child").exists():
        try:
            os.kill(int((notes / "child").read_text()), signal.SIGTERM)
        except OSError:
            pass


def alive(pid: int) -> bool:
    if os.name == "nt":
        listed = subprocess.run(["tasklist", "/fi", f"PID eq {pid}"], text=True,  # nosec B603 B607 - fixed tool and arguments
                                capture_output=True, check=False).stdout
        return str(pid) in listed
    stat = Path(f"/proc/{pid}/stat")
    if stat.exists() and stat.read_text().rsplit(")", 1)[1].split()[0] == "Z":
        return False        # ended, only not collected yet: containers may have no init
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def gone(pid: int, seconds=5.0) -> bool:
    end = time.monotonic() + seconds
    while alive(pid) and time.monotonic() < end:
        time.sleep(0.05)
    return not alive(pid)


# ── told to stop ─────────────────────────────────────────────────────────────

@posix_only
@pytest.mark.parametrize("signum, code, words", [
    (signal.SIGTERM, 143, "the run was told to stop"),
    (signal.SIGINT, 130, "the run was stopped with Ctrl-C"),
], ids=["term", "ctrl-c"])
def test_a_stopped_run_closes_and_says_so(home, signum, code, words):
    home.patch(NOTE_CLOSED)
    process = home.start(FIRST, step("slow_wait"), AFTER)
    home.wait_for("waiting")
    process.send_signal(signum)
    assert process.wait(20) == code
    assert home.has("closed") and home.finished() and not home.has("after")
    report = home.report()
    assert (report["status"], report["problem"]) == ("incomplete", words)
    assert [s["status"] for s in report["steps"]] == ["passed"]


@posix_only
def test_stopped_while_a_session_opens(home):
    home.patch(OPENS_SLOWLY)
    process = home.start(FIRST)
    home.wait_for("waiting")
    process.terminate()
    assert process.wait(20) == 143
    assert home.has("closed") and home.finished() and not home.has("first")
    assert home.report()["problem"] == "the run was told to stop"


@posix_only
def test_stopped_between_two_tries_of_a_step(home):
    process = home.start(step("slow_fail", retry=3), AFTER)
    home.wait_for("waiting")
    time.sleep(0.5)
    process.terminate()
    assert process.wait(20) == 143
    assert (home.notes / "tries").read_text() == "x" and not home.has("after")
    assert home.report()["status"] == "incomplete" and home.finished()


@posix_only
def test_a_stop_during_a_blocking_step_ends_the_run_after_it(home):
    """The step cannot be interrupted; the next one must not start."""
    process = home.start(step("slow_stuck", seconds=1.5), AFTER)
    home.wait_for("waiting")
    process.terminate()
    assert process.wait(20) == 143
    assert home.finished() and not home.has("after")


def test_a_stop_reaches_sub_steps_that_never_wait():
    """A loop's sub-steps follow each other at once, unlike the steps of a flow."""
    import asyncio
    from stepper.engine.interfaces import ActionStrategy, StepConfig, StepResult
    ran = []

    class Quick(ActionStrategy):
        action_name = "quick"
        params = ()

        async def _execute(self, page, step, resolver, context, behaviour=None):
            ran.append(step.description)
            asyncio.current_task().cancel()     # the stop arrives while this one works
            return StepResult(step=step, status="passed")

    async def loop_of_sub_steps():
        for name in ("one", "two", "three"):
            await Quick().execute(None, StepConfig(action="quick", description=name), None)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(loop_of_sub_steps())
    assert ran == ["one"]


@posix_only
def test_a_second_sigterm_does_not_cut_the_closing_short(home):
    home.patch(NOTE_CLOSED.replace('    (Path', '    import asyncio; await asyncio.sleep(1)\n    (Path'))
    process = home.start(step("slow_wait"))
    home.wait_for("waiting")
    process.terminate()
    time.sleep(0.4)
    process.terminate()
    assert process.wait(20) == 143
    assert home.has("closed") and home.finished()


@posix_only
def test_an_ignored_ctrl_c_stays_ignored(home):
    """What a shell sets for a job in the background."""
    def ignore():
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    process = home.start(step("slow_stuck", seconds=1), AFTER, preexec_fn=ignore)
    home.wait_for("waiting")
    process.send_signal(signal.SIGINT)
    assert process.wait(20) == 0 and home.has("after")
    assert home.report()["status"] == "passed"


# ── the time limit of run_flow ───────────────────────────────────────────────

#: Long enough for the run to reach its waiting step; Windows starts processes slowly.
LIMIT_S = 20 if os.name == "nt" else 6


def run_flow(*steps, timeout_s):
    return agent_api.run_flow("zz_slow", flow={"steps": list(steps)}, timeout_s=timeout_s)


def test_the_time_limit_stops_the_run_and_keeps_its_steps(home):
    got = run_flow(FIRST, step("slow_child"), step("slow_wait"), AFTER, timeout_s=LIMIT_S)
    assert got["ran"] and got["timed_out"] and got["exit_code"] is None
    assert got["status"] == "incomplete" and got["error"].startswith(f"stopped after {LIMIT_S}s")
    assert [s["status"] for s in got["steps"]] == ["passed", "passed"]
    if os.name != "nt":
        assert got["problem"] == "the run was told to stop" and home.finished()
    assert not home.has("after") and gone(int((home.notes / "child").read_text()))


def test_a_stuck_run_is_ended_by_force_with_what_it_started(home):
    neighbour = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])  # nosec B603 - our own interpreter
    try:
        began = time.monotonic()
        got = run_flow(step("slow_child"), step("slow_stuck"), AFTER, timeout_s=LIMIT_S)
        assert time.monotonic() - began < LIMIT_S + run_process.GRACE_S + 5
        assert got["timed_out"] and got["status"] == "incomplete" and not home.has("after")
        assert gone(int((home.notes / "child").read_text()))
        assert neighbour.poll() is None, "only the run's own processes end"
    finally:
        neighbour.kill()
        neighbour.wait()


@posix_only
def test_a_run_that_ends_by_itself_during_the_stop_keeps_its_result(tmp_path):
    code = "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(2.5)"
    done = run_process.run([sys.executable, "-c", code], cwd=str(tmp_path),
                           env=dict(os.environ), timeout=1.5)
    assert done.returncode == 0


def test_stopping_a_process_that_already_ended_does_nothing():
    process = subprocess.Popen([sys.executable, "-c", ""])  # nosec B603 - our own interpreter
    process.wait()
    assert run_process.stop(process) is True and run_process.stop(process) is True


# ── the caller ───────────────────────────────────────────────────────────────

@posix_only
def test_ctrl_c_in_the_program_that_waits_stops_the_run(home):
    code = ("from stepper import agent_api; "
            f"agent_api.run_flow('zz_slow', flow={{'steps': {[FIRST, step('slow_wait'), AFTER]!r}}})")
    env = {**os.environ, "PYTHONPATH": str(project.PACKAGE_ROOT.parent)}
    caller = subprocess.Popen([sys.executable, "-c", code], env=env,  # nosec B603 - our own interpreter and a fixed script
                              stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        home.wait_for("waiting")
        run_pid = int((home.notes / "first").read_text())
        caller.send_signal(signal.SIGINT)
        assert caller.wait(20) != 0
        assert not alive(run_pid) and home.finished() and not home.has("after")
    finally:
        caller.kill()
        caller.wait()


def test_a_run_that_prints_a_lot_leaves_only_its_end_in_memory(home, monkeypatch):
    import tracemalloc
    seen = {}
    real = run_process.run

    def run(*args, **kwargs):
        tracemalloc.start()
        try:
            seen["done"] = real(*args, **kwargs)
            seen["peak"] = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        return seen["done"]

    monkeypatch.setattr(run_process, "run", run)
    got = run_flow(step("slow_print"), timeout_s=120)
    assert got["status"] == "passed"
    assert len(seen["done"].stdout) <= run_process.OUTPUT_TAIL_BYTES
    assert seen["peak"] < 5 * 1024 * 1024


def test_the_end_of_the_output_and_the_exit_code_are_kept():
    code = "for n in range(100000): print('line', n)\nraise SystemExit(3)"
    done = run_process.run([sys.executable, "-c", code], cwd=".", env=dict(os.environ), timeout=60)
    assert done.returncode == 3
    assert done.stdout.splitlines()[-30:] == [f"line {n}" for n in range(99970, 100000)]


def test_outside_the_main_thread_a_run_goes_as_before():
    from stepper import run_stop

    async def answer():
        return 7
    got = []
    thread = threading.Thread(target=lambda: got.append(run_stop.run(answer())))
    thread.start()
    thread.join()
    assert got == [7]


# ── cancelled, or the caller is gone ─────────────────────────────────────────

def test_cancel_stops_the_run_and_says_so(home):
    cancel = threading.Event()
    got = []
    thread = threading.Thread(target=lambda: got.append(agent_api.run_flow(
        "zz_slow", flow={"steps": [FIRST, step("slow_wait"), AFTER]}, timeout_s=120,
        cancel=cancel)))
    thread.start()
    home.wait_for("waiting")
    cancel.set()
    thread.join(20)
    (report,) = got
    assert report["ran"] and report["status"] == "incomplete" and not report["timed_out"]
    assert report["error"].startswith("the call was cancelled") and report["exit_code"] is None
    assert report["problem"] == "the run was told to stop" and home.finished()
    assert not home.has("after")


def test_cancelled_before_it_starts_nothing_runs(home):
    cancel = threading.Event()
    cancel.set()
    got = agent_api.run_flow("zz_slow", flow={"steps": [FIRST]}, cancel=cancel)
    assert got["ran"] is False and "cancelled" in got["error"]
    assert not home.has("first") and agent_api.list_runs()["runs"] == []


def test_the_mcp_tool_stops_its_run_when_the_call_is_cancelled(home):
    """What the server does with a cancelled call; test_mcp_cancel.py has a real server."""
    anyio = pytest.importorskip("anyio")
    from stepper import mcp_server

    async def client():
        with anyio.fail_after(60):
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(lambda: mcp_server.run_flow(
                    "zz_slow", flow={"steps": [FIRST, step("slow_wait"), AFTER]}))
                while not home.has("waiting"):
                    await anyio.sleep(0.05)
                tasks.cancel_scope.cancel()

    anyio.run(client)
    # The call only ends once its run has.
    assert home.finished() and not home.has("after")


CALLERS = {
    "run_flow": "agent_api.run_flow('zz_slow', flow={'steps': steps})",
    "start_run": "got = agent_api.start_run('zz_saved'); time.sleep(120)",
}


def killed_caller(home, how, *steps):
    """Run `steps` from another process, and kill that process while the run waits."""
    saved = home.folder / "sites" / "slow" / "workflows" / "zz_saved.json"
    saved.parent.mkdir()
    saved.write_text(json.dumps({"steps": steps}), encoding="utf-8")
    code = f"import time; from stepper import agent_api; steps = {list(steps)!r}; {CALLERS[how]}"
    env = {**os.environ, "PYTHONPATH": str(project.PACKAGE_ROOT.parent)}
    caller = subprocess.Popen([sys.executable, "-c", code], env=env)  # nosec B603 - our own interpreter and a fixed script
    try:
        home.wait_for("waiting")
    finally:
        caller.kill()
        caller.wait()
    return int((home.notes / "first").read_text())


@pytest.mark.parametrize("how", CALLERS)
def test_a_run_whose_caller_was_killed_stops_itself(home, how):
    run = killed_caller(home, how, FIRST, step("slow_child"), step("slow_wait"), AFTER)
    assert gone(run, 6)
    assert gone(int((home.notes / "child").read_text()), 2)      # though the run closed cleanly
    assert home.finished() and not home.has("after")
    assert home.report()["problem"] == "the run was stopped: the program that started it is gone"


def test_a_stuck_run_whose_caller_was_killed_ends_by_force(home):
    run = killed_caller(home, "run_flow", FIRST, step("slow_child"), step("slow_stuck"), AFTER)
    assert gone(run, 8 if os.name == "nt" else 6)
    assert gone(int((home.notes / "child").read_text()), 2)
    assert home.report()["status"] == "incomplete" and not home.has("after")


def test_a_run_started_by_hand_needs_no_caller(home):
    """Its input is closed, as in a script or a scheduled job, and it runs to its end."""
    process = home.start(FIRST, step("slow_stuck", seconds=1), AFTER)
    assert process.wait(60) == 0 and home.has("after")
    assert home.report()["status"] == "passed"


def test_what_a_run_starts_cannot_read_the_pipe(home):
    code = ("import os; from stepper import run_stop; from stepper.run_process import CALLER_PIPE_VAR as V\n"
            "import asyncio\n"
            "async def main():\n"
            "    print(repr(os.read(0, 1)), V in os.environ)\n"
            "run_stop.run(main())")
    began = time.monotonic()
    # With the pipe still at 0 the read would wait for a word that only a stop sends.
    done = run_process.run([sys.executable, "-c", code], cwd=str(home.notes), timeout=60,
                           env={**os.environ, "PYTHONPATH": str(project.PACKAGE_ROOT.parent)})
    assert done.stdout.split() == ["b''", "False"] and time.monotonic() - began < 30
