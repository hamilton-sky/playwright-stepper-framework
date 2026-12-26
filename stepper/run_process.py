"""
Start a `stepper run` child in a process group of its own, and stop it as a whole.

A run opens a browser, which is several more processes. Ending only the child would
trust all of them to notice. So the child leads its own group: a stop asks the child to
close by itself (run_stop.py), and after a grace ends whatever is left of the group.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess  # nosec B404 - runs this package's own CLI as a child
import tempfile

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


def run(cmd: list[str], *, cwd: str, env: dict, timeout: float,
        **popen) -> subprocess.CompletedProcess:
    """
    Run `cmd` to its end; `stdout` holds the end of what it printed, errors included.

    Raises subprocess.TimeoutExpired, with that output, for a run stopped at `timeout`;
    one that came to its own end while it was being stopped is answered as usual. Any
    other way out of the wait, such as Ctrl-C here, stops the run first.
    """
    # A file, not a pipe: a run may print more than a caller should hold in memory.
    with tempfile.TemporaryFile() as out:
        process = subprocess.Popen(  # nosec B603 - argv list, no shell; built by agent_api._run_command
            cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out,
            stderr=subprocess.STDOUT, **own_group(), **popen)
        timed_out = False
        try:
            process.wait(timeout)
        except subprocess.TimeoutExpired:
            timed_out = not (stop(process) and process.returncode in _OWN_END)
        except BaseException:
            stop(process)
            raise
        out.seek(max(0, out.seek(0, os.SEEK_END) - OUTPUT_TAIL_BYTES))
        output = out.read().decode("utf-8", "replace")
    if timed_out:
        raise subprocess.TimeoutExpired(cmd, timeout, output=output)
    return subprocess.CompletedProcess(cmd, process.returncode, output, "")


def stop(process: subprocess.Popen, grace_s: float = GRACE_S) -> bool:
    """
    End `process` and everything it started. True when it closed by itself in time.

    On Windows a process cannot be asked to end this way, so there it is by force.
    """
    if process.poll() is not None:
        return True
    if os.name == "nt":
        _end_tree_on_windows(process)
        return False
    in_time = False
    try:
        # The run only: its browser has to live long enough to be closed.
        process.terminate()
        process.wait(grace_s)
        in_time = True
    except subprocess.TimeoutExpired:
        pass
    finally:
        # Also after a clean end, for anything the run left behind. PermissionError is
        # what macOS answers for a group whose members have all ended.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()
    return in_time


def _end_tree_on_windows(process: subprocess.Popen) -> None:
    with contextlib.suppress(OSError):
        subprocess.run(  # nosec B603 B607 - argv list, no shell; the pid is our own child's
            ["taskkill", "/pid", str(process.pid), "/t", "/f"], capture_output=True, check=False)
    if process.poll() is None:
        process.terminate()                 # taskkill did not manage: that one process only
    process.wait()
