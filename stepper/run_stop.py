"""
The run's own side of being stopped: a clean end after SIGTERM, after Ctrl-C, or when the
program that started it says so or is gone.

`stepper run` gives its coroutine to `run()` here instead of asyncio.run. The first
stop cancels it, so the step that is going ends where it waits, no other step starts,
the sessions close and finished.json says that the run was stopped. A run that reached
its end before the stop did keeps its own result.

run_process.py is the other side: the program that started the run and stops it.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import subprocess  # nosec B404 - taskkill, for a stuck run on Windows
import threading
import time

from stepper import run_process

#: What the shell reports for a process ended by each signal: 128 + its number.
EXIT_INTERRUPTED = 130
EXIT_TERMINATED = 143

TOLD = "the run was told to stop"
CALLER_GONE = "the run was stopped: the program that started it is gone"


class Stopped(KeyboardInterrupt):
    """The run was stopped before its end. `exit_code` is what the command returns."""

    def __init__(self, message: str, exit_code: int):
        super().__init__(message)
        self.exit_code = exit_code


class _Stop:
    """One run's request to stop, set from a signal handler."""

    def __init__(self):
        self.asked: Stopped | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task | None = None

    async def follow(self, main):
        self._loop, self._task = asyncio.get_running_loop(), asyncio.current_task()
        if self.asked:
            self._cancel()
        return await main

    def _cancel(self) -> None:
        self._task.cancel(str(self.asked))

    def on_signal(self, signum, frame) -> None:
        if self.asked:
            if signum == signal.SIGINT:
                raise KeyboardInterrupt     # a second Ctrl-C does not wait for the closing
            return
        if signum == signal.SIGINT:
            self.ask("the run was stopped with Ctrl-C", EXIT_INTERRUPTED)
        else:
            self.ask(TOLD)

    def ask(self, why: str, exit_code: int = EXIT_TERMINATED) -> None:
        """Stop the run, from any thread. The first reason wins."""
        if self.asked:
            return
        self.asked = Stopped(why, exit_code)
        if self._loop is not None and not self._loop.is_closed():
            # Not cancel() itself: this also wakes a loop that is waiting for something.
            self._loop.call_soon_threadsafe(self._cancel)


def _watch_caller(stop: _Stop) -> None:
    """Follow the pipe of the program that started this run, when it gave one."""
    if os.environ.pop(run_process.CALLER_PIPE_VAR, None) is None:
        return
    # Kept away from stdin: something the run starts could read the word meant for us.
    pipe = os.dup(0)
    with open(os.devnull, "rb") as nothing:
        os.dup2(nothing.fileno(), 0)

    def follow():
        try:
            word = os.read(pipe, 1)
        except OSError:
            word = b""
        stop.ask(TOLD if word else CALLER_GONE)
        # Nobody may be left to do this for a run that is stuck.
        time.sleep(run_process.GRACE_S)
        _end_by_force()

    threading.Thread(target=follow, name="stepper-caller", daemon=True).start()


def _end_by_force() -> None:
    """End this process and what it started. Never returns."""
    if os.name == "nt":
        with contextlib.suppress(OSError):
            subprocess.run(["taskkill", "/pid", str(os.getpid()), "/t", "/f"],  # nosec B603 B607 - argv list, no shell; our own pid
                           capture_output=True, check=False)
    elif os.getpgrp() == os.getpid():       # our own group, never the caller's
        os.killpg(os.getpid(), signal.SIGKILL)
    os._exit(EXIT_TERMINATED)


def run(main):
    """asyncio.run(main) that can be stopped cleanly. Raises Stopped when it was."""
    if threading.current_thread() is not threading.main_thread():
        return asyncio.run(main)            # only the main thread may handle signals
    stop = _Stop()
    before = {}
    for signum in (signal.SIGINT, signal.SIGTERM):
        # One that is ignored stays ignored: a shell does that for a job in the background.
        if signal.getsignal(signum) is not signal.SIG_IGN:
            before[signum] = signal.signal(signum, stop.on_signal)
    try:
        _watch_caller(stop)
        return asyncio.run(stop.follow(main))
    except BaseException as exc:
        if stop.asked and not isinstance(exc, KeyboardInterrupt):
            raise stop.asked from exc
        raise
    finally:
        for signum, handler in before.items():
            signal.signal(signum, handler)
