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
import atexit
import contextlib
import ctypes
import logging
import os
import signal
import subprocess  # nosec B404 - taskkill, for a stuck run on Windows
import threading
import time

from stepper import run_process

logger = logging.getLogger(__name__)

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


class _BasicLimits(ctypes.Structure):
    """JOBOBJECT_BASIC_LIMIT_INFORMATION."""
    _fields_ = [
        ("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
        ("flags", ctypes.c_uint32),
        ("min_working_set", ctypes.c_size_t), ("max_working_set", ctypes.c_size_t),
        ("active_processes", ctypes.c_uint32), ("affinity", ctypes.c_size_t),
        ("priority", ctypes.c_uint32), ("scheduling", ctypes.c_uint32),
    ]


class _ExtendedLimits(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION."""
    _fields_ = [
        ("basic", _BasicLimits), ("io_counters", ctypes.c_uint64 * 6),
        ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t), ("peak_job_memory", ctypes.c_size_t),
    ]


class _WindowsJob:
    """
    What stands in for a process group on Windows: this process and all it starts from now on.

    Windows can't end the leftovers of a process that has already ended, so the run
    arranges it before that. After end_with_us() the system ends every member when this
    process does, in whichever way. A run that nobody stops leaves its members alone.
    """

    _EXTENDED_LIMITS = 9
    _KILL_ON_JOB_CLOSE = 0x2000

    def __init__(self):
        self._api = api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.CreateJobObjectW.restype = api.GetCurrentProcess.restype = ctypes.c_void_p
        api.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        api.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        api.SetInformationJobObject.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        # Never closed here: the end of this process closes it.
        self._job = self._check(api.CreateJobObjectW(None, None))
        self._check(api.AssignProcessToJobObject(self._job, api.GetCurrentProcess()))

    @staticmethod
    def _check(result):
        if not result:
            raise ctypes.WinError(ctypes.get_last_error())
        return result

    def end_with_us(self) -> None:
        limits = _ExtendedLimits()
        limits.basic.flags = self._KILL_ON_JOB_CLOSE
        self._check(self._api.SetInformationJobObject(
            self._job, self._EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)))


def _end_leftovers_with_us(job: _WindowsJob | None, caller_gone: bool) -> None:
    """Have whatever the run leaves behind end when it ends."""
    if job is not None:
        try:
            job.end_with_us()
        except OSError as exc:
            logger.warning("what this run started may outlive it: %s", exc)
    elif os.name != "nt" and caller_gone:
        # A caller that is there ends our group itself, after reading our exit code.
        atexit.register(_end_by_force)


def _watch_caller(stop: _Stop) -> None:
    """Follow the pipe of the program that started this run, when it gave one."""
    if os.environ.pop(run_process.CALLER_PIPE_VAR, None) is None:
        return
    # Kept away from stdin: something the run starts could read the word meant for us.
    pipe = os.dup(0)
    with open(os.devnull, "rb") as nothing:
        os.dup2(nothing.fileno(), 0)
    job = None
    if os.name == "nt":
        try:
            job = _WindowsJob()
        except OSError as exc:
            logger.warning("what this run starts may outlive it when it is stopped: %s", exc)

    def follow():
        try:
            word = os.read(pipe, 1)
        except OSError:
            word = b""
        _end_leftovers_with_us(job, caller_gone=not word)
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
