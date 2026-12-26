"""
Start a `stepper run` child in a process group of its own, and stop it as a whole.

A run opens a browser, which is several more processes. Ending only the child would
trust all of them to notice. So the child leads its own group: a stop asks the child to
close by itself (run_stop.py), and after a grace ends whatever is left of the group.

The child also reads a pipe whose other end this process holds open. When this process
dies, in whichever way, the system closes that end and the run stops itself. So whoever
starts a run must keep the Popen: letting go of it closes the pipe too.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess  # nosec B404 - runs this package's own CLI as a child
import tempfile
import threading
import time

#: Tells `stepper run` that its stdin is the pipe described above.
CALLER_PIPE_VAR = "STEPPER_CALLER_PIPE"

#: What the pipe says for "stop". Its end, with nothing said, means the caller is gone.
STOP_WORD = b"s"

GRACE_S = 5.0

#: How much of the end of a run's output is read back. The rest stays on disk.
OUTPUT_TAIL_BYTES = 256 * 1024

#: The exit codes of a run that came to its own end: every step fine, or not.
_OWN_END = (0, 1)


def own_group() -> dict:
    """The subprocess options that make a child lead its own process group."""
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


class Cancelled(Exception):
    """The caller cancelled the run. `output` is the end of what it printed."""

    def __init__(self, output: str):
        super().__init__("the run was cancelled")
        self.output = output


def start(cmd: list[str], *, cwd: str, env: dict, stdout, **popen) -> subprocess.Popen:
    """Start a run that can be stopped, and that stops itself when this process is gone."""
    return subprocess.Popen(  # nosec B603 - argv list, no shell; built by agent_api._run_command
        cmd, cwd=cwd, env={**env, CALLER_PIPE_VAR: "1"}, stdin=subprocess.PIPE,
        stdout=stdout, stderr=subprocess.STDOUT, **own_group(), **popen)


def let_go(process) -> None:
    """Close this end of the pipe of a run that has ended."""
    if getattr(process, "stdin", None) is not None:
        with contextlib.suppress(OSError):
            process.stdin.close()


def run(cmd: list[str], *, cwd: str, env: dict, timeout: float,
        cancel: threading.Event | None = None, **popen) -> subprocess.CompletedProcess:
    """
    Run `cmd` to its end; `stdout` holds the end of what it printed, errors included.

    Raises subprocess.TimeoutExpired, with that output, for a run stopped at `timeout`,
    and Cancelled for one stopped because `cancel` was set. One that came to its own end
    while it was being stopped is answered as usual. Any other way out of the wait, such
    as Ctrl-C here, stops the run first.
    """
    # A file, not a pipe: a run may print more than a caller should hold in memory.
    with tempfile.TemporaryFile() as out:
        process = start(cmd, cwd=cwd, env=env, stdout=out, **popen)
        stopped = False
        try:
            ended = _wait(process, timeout, cancel)
        except BaseException:
            stop(process)
            raise
        if not ended:
            stopped = not (stop(process) and process.returncode in _OWN_END)
        let_go(process)
        out.seek(max(0, out.seek(0, os.SEEK_END) - OUTPUT_TAIL_BYTES))
        output = out.read().decode("utf-8", "replace")
    if stopped and cancel is not None and cancel.is_set():
        raise Cancelled(output)
    if stopped:
        raise subprocess.TimeoutExpired(cmd, timeout, output=output)
    return subprocess.CompletedProcess(cmd, process.returncode, output, "")


def _wait(process: subprocess.Popen, timeout: float, cancel: threading.Event | None) -> bool:
    """Wait for the end. False when the time is up or `cancel` was set first."""
    end = time.monotonic() + timeout
    while (left := end - time.monotonic()) > 0 and not (cancel is not None and cancel.is_set()):
        try:
            process.wait(left if cancel is None else min(left, 0.2))
            return True
        except subprocess.TimeoutExpired:
            continue
    return process.poll() is not None


def stop(process: subprocess.Popen, grace_s: float = GRACE_S) -> bool:
    """
    End `process` and everything it started. True when it closed by itself in time.

    The run is asked through its pipe, and by SIGTERM where there is one. Windows has
    none, so there a process that start() did not start can only be ended by force.
    """
    if process.poll() is not None:
        let_go(process)
        return True
    asked = _ask(process)
    if os.name == "nt":
        # A run that closes by itself takes its leftovers along: run_stop._WindowsJob.
        in_time = asked and _ended_within(process, grace_s)
        if not in_time:
            _end_tree_on_windows(process)
        return in_time
    in_time = False
    try:
        # The run only: its browser has to live long enough to be closed.
        process.terminate()
        in_time = _ended_within(process, grace_s)
    finally:
        # Also after a clean end, for anything the run left behind. PermissionError is
        # what macOS answers for a group whose members have all ended.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
    return in_time


def _ask(process: subprocess.Popen) -> bool:
    """Say "stop" on the run's pipe. False when it has none."""
    if process.stdin is None or process.stdin.closed:
        return False
    with contextlib.suppress(OSError):      # it ended meanwhile
        process.stdin.write(STOP_WORD)
        process.stdin.flush()
    let_go(process)
    return True


def _ended_within(process: subprocess.Popen, seconds: float) -> bool:
    try:
        process.wait(seconds)
        return True
    except subprocess.TimeoutExpired:
        return False


def _end_tree_on_windows(process: subprocess.Popen) -> None:
    with contextlib.suppress(OSError):
        subprocess.run(  # nosec B603 B607 - argv list, no shell; the pid is our own child's
            ["taskkill", "/pid", str(process.pid), "/t", "/f"], capture_output=True, check=False)
    if process.poll() is None:
        process.terminate()                 # taskkill did not manage: that one process only
    process.wait()
