# Lock a run's folder while its process is running

Type: task
Status: open
Blocked by: —
Test first: yes
Level: 3
Touches: stepper/engine/reporter/run_lock.py, stepper/engine/reporter/run_report_reporter.py, stepper/bootstrap/pipeline.py, stepper/brightsky/executor.py, stepper/tests/unit/test_run_lock.py, stepper/tests/unit/test_run_progress.py

The brief says a running run cannot be deleted, and a run may be started by the UI, the
CLI or the OS scheduler, so the UI's `RunQueue` does not know about most of them. This
ticket gives every run a lock the OS frees when the process ends, so a delete (ticket
06) can ask "is anyone running in this folder?" exactly (spec.md § Decisions, "How a
delete knows a run is running").

Add `stepper/engine/reporter/run_lock.py` (new), standard library only:
- `hold(path) -> handle`: open (creating) `path` and take an exclusive lock without
  waiting — `fcntl.flock(fd, LOCK_EX | LOCK_NB)` on POSIX, `msvcrt.locking(fd,
  LK_NBLCK, 1)` on Windows, after seeking to byte 0 (map.md sources). Raises `OSError` when another holder has it. The handle keeps
  the file open.
- `release(handle)`: unlock and close; safe to call twice and with `None`.
- `is_held(path) -> bool`: `False` when the file does not exist (never creates it);
  otherwise try the lock without waiting, and if it was free release it again and answer
  `False`. A symlink at `path` is treated as held (refuse, never follow).
- Also a `hold_waiting(path, timeout_s)` that retries `hold` with short sleeps until the
  timeout, then raises `TimeoutError`; ticket 03 uses it for schedules.json.

In `RunReportReporter.open()` (stepper/engine/reporter/run_report_reporter.py), right
after `create_test_report_dir`, hold `<run folder>/run.lock` and keep the handle on the
reporter. Add `RunReportReporter.release()`.

Every caller of `pipeline.prepare_run` must release that lock, or a run's folder reads
as running (and cannot be deleted) for the rest of a long-lived process. There are three
such callers outside tests: `run` and `run_data_rows` in `stepper/bootstrap/pipeline.py`
and `PipelineExecutor.execute` in `stepper/brightsky/executor.py` (search for
`prepare_run(`). Add `pipeline.close_run(prepared, sessions)`: `await
sessions.close_all()`, then, in a `finally`, `prepared.test_reporter.release()` when
there is a test reporter. Replace the `await sessions.close_all()` that follows
`prepare_run` in all three callers with it (and in the usage example in `run`'s
docstring), so the lock is held while the browser writes the video and freed even when
closing raised. `discard()` must release the lock first and treat `run.lock` like
`launch.json`: a folder holding only those two (top level, not symlinks) is still
removed. A process that exits frees the lock anyway; `close_run` is for the ones that
live on (BrightSky's verifier, tests).

A failure to take the lock (a read-only folder) logs a warning and the run goes on; a
run must never fail because of its lock.

## Not in this ticket

- Anything that deletes: `agent_api.delete_run` and friends are ticket 06.
- Locking schedules.json: ticket 03 uses `hold_waiting` from here.

## Done when

- `python3 -m pytest stepper/tests/unit/test_run_lock.py -q` passes: a second `hold` on
  a held path raises `OSError`, `is_held` is true while held and false after `release`,
  false for a missing file (and does not create it), true for a symlink, and true from a
  child process while the parent holds it (`subprocess` with `sys.executable`).
- `python3 -m pytest stepper/tests/unit/test_run_progress.py -q` passes, including new
  cases: `open()` leaves `run.lock` held, `release()` frees it, `discard()` removes a
  folder holding only `launch.json` and `run.lock`, and `pipeline.close_run` releases
  the lock both when `close_all()` returns and when it raises.
- `test_run_lock.py` also reads the source of every module under `stepper/` (tests
  excluded) that calls `prepare_run(` and fails unless it also calls `close_run(`; it
  passes with `stepper/bootstrap/pipeline.py` and `stepper/brightsky/executor.py`, and
  all existing BrightSky tests still pass.
- All existing tests still pass (the Test command in commands.md).

```check
$ python3 -m pytest stepper/tests/unit/test_run_lock.py stepper/tests/unit/test_run_progress.py -q
prints passed
$ python3 -m pytest stepper/tests/unit/test_brightsky_executor.py stepper/tests/unit/test_brightsky_executors.py stepper/tests/unit/test_brightsky_verify.py -q
prints passed
$ python3 -m pytest stepper/tests/unit/ -q --deselect "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]"
prints passed
```

## Reference

- spec.md § Decisions ("How a delete knows a run is running"), § Interfaces (`run_lock`)
- stepper/engine/reporter/run_report_reporter.py (`open`, `discard`), stepper/bootstrap/pipeline.py (`run`, `run_data_rows`, `prepare_run`), stepper/brightsky/executor.py (`PipelineExecutor.execute`)
- stepper/tests/unit/test_run_progress.py (the discard rules)

## Answer
