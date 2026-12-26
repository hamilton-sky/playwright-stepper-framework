"""
The run's own side of being stopped: SIGTERM or Ctrl-C becomes a clean end.

`stepper run` gives its coroutine to `run()` here instead of asyncio.run. The first
stop cancels it, so the step that is going ends where it waits, no other step starts,
the sessions close and finished.json says that the run was stopped. A run that reached
its end before the stop did keeps its own result.

run_process.py is the other side: the program that started the run and stops it.
"""

from __future__ import annotations

import asyncio
import signal
import threading

#: What the shell reports for a process ended by each signal: 128 + its number.
EXIT_INTERRUPTED = 130
EXIT_TERMINATED = 143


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
        self.asked = (Stopped("the run was stopped with Ctrl-C", EXIT_INTERRUPTED)
                      if signum == signal.SIGINT else
                      Stopped("the run was told to stop", EXIT_TERMINATED))
        if self._loop is not None and not self._loop.is_closed():
            # Not cancel() itself: this also wakes a loop that is waiting for something.
            self._loop.call_soon_threadsafe(self._cancel)


def run(main):
    """asyncio.run(main), ended cleanly by SIGTERM or Ctrl-C. Raises Stopped when it was."""
    if threading.current_thread() is not threading.main_thread():
        return asyncio.run(main)            # only the main thread may handle signals
    stop = _Stop()
    before = {}
    for signum in (signal.SIGINT, signal.SIGTERM):
        # One that is ignored stays ignored: a shell does that for a job in the background.
        if signal.getsignal(signum) is not signal.SIG_IGN:
            before[signum] = signal.signal(signum, stop.on_signal)
    try:
        return asyncio.run(stop.follow(main))
    except BaseException as exc:
        if stop.asked and not isinstance(exc, KeyboardInterrupt):
            raise stop.asked from exc
        raise
    finally:
        for signum, handler in before.items():
            signal.signal(signum, handler)
