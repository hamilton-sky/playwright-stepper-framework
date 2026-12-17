import asyncio
import importlib.util
import signal
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from unittest.mock import AsyncMock, MagicMock


TARGET = Path(__file__).resolve().parents[3] / "stepper/tests/unit/test_parallel_action.py"
WATCHDOG = "parallel overlap watchdog expired before all three substeps arrived"


@contextmanager
def outer_bound():
    def expired(signum, frame):
        raise RuntimeError("acceptance harness exceeded its outer bound")

    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(30)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


def observe_target(monkeypatch):
    spec = importlib.util.spec_from_file_location("release_overlap_target", TARGET)
    target = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(target)
    page = MagicMock()
    page.context.new_page = AsyncMock(side_effect=lambda: MagicMock(close=AsyncMock()))
    entries = []
    exits = []
    tasks = []
    execute = target.ActionStrategy.execute

    async def observed_execute(action, *args, **kwargs):
        if isinstance(action, target.ParallelAction):
            return await execute(action, *args, **kwargs)
        entries.append(len(exits))
        tasks.append(asyncio.current_task())
        try:
            return await execute(action, *args, **kwargs)
        finally:
            exits.append(action)

    monkeypatch.setattr(target.ActionStrategy, "execute", observed_execute)
    return lambda: target.test_sub_steps_actually_run_concurrently(page), target, entries, tasks


# **O1 — Concurrent under clock pressure.** The existing default-mode test passes after an independent observer sees all three substeps enter before any exits, under conditions that exceed the baseline timing threshold.
def test_concurrent_under_clock_pressure(monkeypatch):
    run, target, entries, tasks = observe_target(monkeypatch)
    clock = SimpleNamespace(monotonic=lambda: 1.0 if entries else 0.0)
    monkeypatch.setattr(target, "time", clock, raising=False)
    failure = None
    with outer_bound():
        try:
            run()
        except AssertionError as error:
            failure = error
    assert entries == [0, 0, 0] and len(set(tasks)) == 3
    assert failure is None, f"the overlap test rejected concurrent work under clock pressure: {failure}"


# **O2 — Serial watchdog.** A serial execution substitute reaches its first substep, blocks before the second arrives and triggers the real bounded watchdog with the exact message specified below.
def test_serial_watchdog(monkeypatch):
    run, _, entries, _ = observe_target(monkeypatch)
    pending_first = []

    async def serial(awaitables):
        try:
            first = asyncio.ensure_future(awaitables[0])
            await asyncio.sleep(0)
            pending_first.append(entries == [0] and not first.done())
            results = [await first]
            for item in awaitables[1:]:
                results.append(await item)
            return results
        finally:
            for item in awaitables[1:]:
                item.close()

    monkeypatch.setattr(asyncio, "gather", lambda *items, **kwargs: serial(items))
    message = None
    with outer_bound():
        try:
            run()
        except AssertionError as error:
            message = str(error)
    assert pending_first == [True], "the serial substitute did not reach a waiting first substep"
    assert message == WATCHDOG, f"expected the overlap watchdog, observed {message!r}"
