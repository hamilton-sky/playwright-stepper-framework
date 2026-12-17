"""run_lock: the OS lock on a run's folder, and the callers that must free it."""
import asyncio
import os
import re
import subprocess  # nosec B404 - the test starts child processes with argv lists
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from stepper.engine.reporter import run_lock

REPO = Path(__file__).resolve().parents[3]


def _child(code, path):
    env = dict(os.environ, PYTHONPATH=str(REPO))
    return subprocess.run([sys.executable, "-c", code, str(path)], env=env, text=True,  # nosec B603 - sys.executable or a fixed tool, fixed argv, no shell
                          capture_output=True, timeout=60)


def test_a_second_hold_on_a_held_path_raises(tmp_path):
    path = tmp_path / "run.lock"
    handle = run_lock.hold(path)
    try:
        with pytest.raises(OSError):
            run_lock.hold(path)
    finally:
        run_lock.release(handle)


def test_is_held_while_held_and_not_after_release(tmp_path):
    path = tmp_path / "run.lock"
    handle = run_lock.hold(path)
    assert run_lock.is_held(path) is True
    run_lock.release(handle)
    assert run_lock.is_held(path) is False
    run_lock.hold(path)  # free again: the probe did not leave it locked


def test_release_is_safe_twice_and_with_none(tmp_path):
    handle = run_lock.hold(tmp_path / "run.lock")
    run_lock.release(handle)
    run_lock.release(handle)
    run_lock.release(None)


def test_a_missing_file_is_not_held_and_is_not_created(tmp_path):
    path = tmp_path / "run.lock"
    assert run_lock.is_held(path) is False
    assert not path.exists()


def test_a_symlink_counts_as_held(tmp_path):
    target = tmp_path / "target"
    target.write_text("")
    link = tmp_path / "run.lock"
    os.symlink(target, link)
    assert run_lock.is_held(link) is True


def test_held_from_a_child_process_while_the_parent_holds_it(tmp_path):
    path = tmp_path / "run.lock"
    handle = run_lock.hold(path)
    try:
        probe = ("import sys\nfrom pathlib import Path\n"
                 "from stepper.engine.reporter import run_lock\n"
                 "print(run_lock.is_held(Path(sys.argv[1])))\n")
        assert _child(probe, path).stdout.split() == ["True"]
    finally:
        run_lock.release(handle)


def test_hold_waiting_gets_the_lock_once_it_is_freed(tmp_path):
    path = tmp_path / "x.lock"
    first = run_lock.hold(path)
    import threading
    threading.Timer(0.2, run_lock.release, args=(first,)).start()
    second = run_lock.hold_waiting(path, 5)
    run_lock.release(second)


def test_hold_waiting_times_out(tmp_path):
    path = tmp_path / "x.lock"
    handle = run_lock.hold(path)
    try:
        with pytest.raises(TimeoutError):
            run_lock.hold_waiting(path, 0.2)
    finally:
        run_lock.release(handle)


def test_close_run_releases_when_close_all_returns(tmp_path):
    from stepper.bootstrap import pipeline
    from stepper.engine.reporter.run_report_reporter import RunReportReporter
    rep = RunReportReporter(reports_base=str(tmp_path / "r"), test_name="f")
    run = rep.open()
    closed = []

    class Sessions:
        async def close_all(self):
            closed.append(True)

    asyncio.run(pipeline.close_run(SimpleNamespace(test_reporter=rep), Sessions()))
    assert closed == [True]
    assert run_lock.is_held(run / "run.lock") is False


def test_close_run_releases_when_close_all_raises(tmp_path):
    from stepper.bootstrap import pipeline
    from stepper.engine.reporter.run_report_reporter import RunReportReporter
    rep = RunReportReporter(reports_base=str(tmp_path / "r"), test_name="f")
    run = rep.open()

    class Sessions:
        async def close_all(self):
            raise RuntimeError("browser would not close")

    with pytest.raises(RuntimeError):
        asyncio.run(pipeline.close_run(SimpleNamespace(test_reporter=rep), Sessions()))
    assert run_lock.is_held(run / "run.lock") is False


def test_build_session_set_releases_the_lock_when_a_session_constructor_raises(tmp_path, monkeypatch):
    from stepper.bootstrap import pipeline
    from stepper.engine.reporter.run_report_reporter import RunReportReporter
    rep = RunReportReporter(reports_base=str(tmp_path / "r"), test_name="f")
    run = rep.open()
    assert run_lock.is_held(run / "run.lock") is True

    class Broken:
        def session(self, *args, **kwargs):
            raise RuntimeError("constructor failed")

    monkeypatch.setattr(pipeline, "get_domain", lambda name: Broken())
    prepared = SimpleNamespace(cfg=SimpleNamespace(domain="noop"), settings=None,
                               test_reporter=rep)
    with pytest.raises(RuntimeError, match="constructor failed"):
        pipeline.build_session_set(prepared)
    assert run_lock.is_held(run / "run.lock") is False


def test_close_run_without_a_test_reporter(tmp_path):
    from stepper.bootstrap import pipeline

    class Sessions:
        async def close_all(self):
            pass

    asyncio.run(pipeline.close_run(SimpleNamespace(test_reporter=None), Sessions()))


def test_every_module_that_calls_prepare_run_also_calls_close_run():
    callers = []
    for path in (REPO / "stepper").rglob("*.py"):
        if "tests" in path.relative_to(REPO / "stepper").parts:
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"prepare_run\(", text):
            callers.append((path, "close_run(" in text))
    names = {p.relative_to(REPO).as_posix() for p, _ in callers}
    assert {"stepper/bootstrap/pipeline.py", "stepper/brightsky/executor.py"} <= names
    missing = [p.relative_to(REPO).as_posix() for p, ok in callers if not ok]
    assert missing == [], f"call prepare_run( but never close_run(: {missing}"
