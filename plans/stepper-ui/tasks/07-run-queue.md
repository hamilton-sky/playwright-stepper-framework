# Add the run queue: at most N runs at once, the rest wait, Stop ends one

Type: task
Status: resolved
Blocked by: 03, 04
Test first: yes
Level: 3
Story: runs
Touches: stepper/ui/runs.py, stepper/tests/unit/test_ui_runs.py

The UI server starts runs for the page. Each is its own `stepper run` subprocess, started
with ticket 03's `agent_api.start_run`; this class decides when each starts, tracks it to
its end, and stops it. It is a boundary (it starts and kills processes, and a hostile page
would try to flood it), so its limits are part of the job.

The new `stepper/ui/runs.py` (new) holds `RunQueue(max_parallel=3, *, stepper_root=None,
start=None, find=None, max_queued=50)`. `start`/`find` default to `agent_api.start_run`
and `agent_api.find_run`, injectable for tests. `max_parallel` outside 1–8 raises
`ValueError`. All state sits behind one `threading.Lock`: `tick()` runs in a worker thread
while `submit`/`stop` come from request threads.
- `submit(names) -> list[dict]`: each name must match `agent_api`'s flow-name pattern
  (`_NAME`), else `ValueError` naming it and nothing is queued. If the queued count would
  pass `max_queued`, raise `QueueFull` and queue nothing. Each job gets a
  `job_id = secrets.token_hex(8)` and state `queued`.
- `tick()`:
  - for each running job, `find(flow, tag)` until it answers a run id;
  - when `process.poll()` is not None, the job ends: its state is `read_run(run_id)`'s
    status (`passed`, `failed`, `healed`, `empty`, `incomplete`), or `not_started` when no
    folder was found, with the last 30 lines of the child's output file as `error`; the
    output file is deleted;
  - then start queued jobs, oldest first, while fewer than `max_parallel` are running. A
    start answering `started: False` makes the job `not_started` with that error.
- `stop(job_id) -> bool`: a queued job becomes `stopped` and never starts. For a running
  job, end its process tree: on POSIX `os.killpg(pid, SIGTERM)` (ticket 03 started the
  child as the leader of its own group, so the group id is its pid), then `SIGKILL` if it
  is still alive after 5 s; on Windows `taskkill /pid <pid> /t /f`, which ends the process
  and every child it started, falling back to `process.terminate()` (that one process only)
  when `taskkill` fails. Sources for each call: map.md § Decisions so far. Its state becomes `stopped`,
  and its `run_id` stays so the page can link the partial report. A finished or unknown
  job answers False.
- `snapshot() -> list[dict]`: every job in submit order as `{"job_id", "flow", "state",
  "run_id", "error"}`, never the process or the output path; ticket 08 adds the steps. Keep
  at most the 50 newest finished jobs.
- `active() -> bool`: any job queued or running. `shutdown()`: stop every job.

Tests go in the new `stepper/tests/unit/test_ui_runs.py` (new). Most use fake
`start`/`find` with fake process objects (a `poll()` you control), so they are fast and
exact; one starts a real `noop_smoke` with `STEPPER_HOME` pointed at an `init_project`
folder and ticks until it ends `passed`.

## Not in this ticket

- The HTTP routes, the stream and the background task that calls `tick()`: ticket 08.
- `--max-parallel` on the command line: ticket 09.

## Done when

- `python3 -m pytest stepper/tests/unit/test_ui_runs.py -q` passes, showing with fakes
  that five submitted jobs and `max_parallel=3` start three, and the fourth starts on the
  tick after one ends; that a start answering `started: False` ends as `not_started` with
  its error; and that a job whose process ends with no run folder is `not_started` with
  the output's last lines.
- In the same file: `stop()` on a queued job means it is never started; on a running job
  it terminates the process (a real `sleep` subprocess started in its own session is gone
  afterwards) and the state is `stopped`; on an unknown id it answers False.
- In the same file: `submit(["../x"])` raises `ValueError` and queues nothing; 51 jobs
  with `max_queued=50` raises `QueueFull` and queues nothing; `RunQueue(max_parallel=0)`
  and `RunQueue(max_parallel=9)` raise `ValueError`; a real `noop_smoke` ends `passed` with
  a `run_id`.
- `pyrepnix check` exits 0 and prints `0 new`. Every severity counts (spec.md § Decisions):
  `import subprocess` (B404), the `taskkill` call (B603, B607) and the test's `sleep`
  subprocess each need `# nosec <id> - <reason>` on their line.

```check
$ python3 -m pytest stepper/tests/unit/test_ui_runs.py -q
prints passed
$ pyrepnix --no-color check
prints 0 new
```

## Reference

- spec.md § Interfaces (`stepper/ui/runs.py`, new here); § Edge cases
- `stepper/agent_api.py` — `start_run`, `find_run`, `read_run`, `_NAME` (read-only here)

## Answer

**Built**: `stepper/ui/runs.py` (new: `RunQueue`, `QueueFull`), `stepper/tests/unit/test_ui_runs.py` (new, 17 cases). Test-only commit 5c7c938 failed with `No module named 'stepper.ui.runs'` before the code.

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_ui_runs.py -q` printed `17 passed` (five jobs / three slots, fourth starts the tick after an end; `started: False` and a raising start end `not_started` with the error; a process ending with no folder is `not_started` with the last 30 output lines and the file deleted; queued stop never starts; real `sleep` child in its own session is gone after stop and state is `stopped`; unknown id False; `../x` ValueError queues nothing; 51 vs max_queued=50 QueueFull queues nothing; max_parallel 0, 9, -1 ValueError; real `noop_smoke` ends `passed` with a run_id).
- `pyrepnix --no-color check` exit 0, printed `Result: healthy — 60 findings (0 new, 60 in baseline, 3 resolved)`.
- Acceptance tests that call `RunQueue` directly pass; the 13 acceptance failures left are the HTTP routes, stream and CLI (tickets 08, 09).

**Decisions**:
- `max_queued` counts jobs in state `queued` (acceptance POST test: 40 queued, 20 more gives 429).
- `tick()` order per running job: poll, then `find` if no run_id yet (so a folder opened just before exit is still found), then end. A just-started job gets its first `find` on the next tick.
- `stop()` of a running job marks it `stopped` under the lock and kills outside it (the kill can wait 5 s); it then tries `find` once so the run_id stays. A process that already ended but was not yet ticked is also stopped.
- `start` is called as `start(flow, stepper_root=...)`, `find(flow, tag, stepper_root=...)`, `read_run(run_id, stepper_root=...)`.
- A `start` that raises ends the job `not_started` with the message and the queue goes on.
- Ended jobs with a folder carry no `error` (only `not_started` does), as the ticket words it.
- The test's `test_a_finished_run...` ticks twice for the same reason as the first decision.

**Shortcuts taken**: `tick()` holds the lock while it calls `start`/`find`/`read_run` (a Popen and two small directory/file reads), so `snapshot()` can wait a moment; worth splitting only if ticket 08's stream shows lag. `shutdown()` stops jobs one by one, so n stubborn runs can take n x 5 s.

**For later tickets**: 08 must call `tick()` on a timer and `shutdown()` on quit; `snapshot()` rows carry no steps (08 adds them from `read_run`). `QueueFull` and `ValueError` map to 429 and 400.


**Review fixes** (round 1, floor guard): removed the `@pytest.mark.skipif(os.name != "posix")` from the running-job stop test, and the `import os` it left unused. The test now runs on every platform: `stop()` takes the `taskkill` path on Windows, and `Popen(start_new_session=True)` is accepted there. Reran: `17 passed`, `pyrepnix --no-color check` printed `0 new` (exit 0).

**Review fixes** (round 2, pair review; 21 passed, `pyrepnix` 0 new):
1. `_follow` now wraps `find`/`read_run` in try/except Exception. A job whose process has ended ends `incomplete` (run folder found) or `not_started` (none) with the exception text as `error`, its output file is deleted, and the queue goes on; a failure while the process still runs is retried next tick. Tests: unreadable `read_run`, raising `find`.
2. `submit` uses `_NAME.fullmatch`; test `"flow_a\n"` raises.
3. Not changed: `start`/`find`/`read_run` still run under the lock (already named under Shortcuts; minor, no rule).
4. `stop()` polls first: a process that already ended is left to the next tick (answers False) so its real status is kept. The run_id lookup after a kill is unchanged (a child that never opened its folder has none to link).
5. `stop()` now calls `_prune()` after it.

## Review findings (round 1, floor guard)

floor guard: the diff weakens the bar instead of meeting it
skip: stepper/tests/unit/test_ui_runs.py: @pytest.mark.skipif(os.name != "posix", reason="process groups")
if a finding is intended, the ticket needs a line like: Floor: allow <category>

## Review findings (round 2, pair review)

Range reviewed: 0d3021a..ce85f70 (END is HEAD; no later commits). The Answer section was not read. Probed as a hostile caller (level 3): each name in submit(), max_parallel, max_queued, job_id in stop(), the child's output file, and the run folder files that read_run and find_run parse.

QUALITY
1. major stepper/ui/runs.py (_follow, called from tick): nothing guards find() or agent_api.read_run() in tick(), while _launch does guard start(). read_run reads files the child wrote, and _status calls summary.get(...) on whatever summary.json holds. A summary.json that is valid JSON but not an object (a list, say) raises AttributeError out of tick(). _follow runs first in tick(), so the exception repeats on every tick. The job never gets discarded or finished, no queued job ever starts, and the worker thread that ticket 08 adds dies or loops on the error. One malformed run folder stalls the whole queue - wrap the find/read_run work in try/except Exception inside _follow. On error, end that job as "incomplete", or "not_started" when no run was found, with the exception text as error, and still run _discard, so the queue goes on. Add a test with a read_run that raises. (rule: CLAUDE.md "Run Commands": a run's report is read back with `runs`/read_run, and one run's bad folder must not hide the others' status; otherwise no rule)
2. minor stepper/ui/runs.py (submit): the guard uses agent_api._NAME.match with a `$` pattern, so "flow_a\n" passes (checked: True). It is then handed to start_run and find_run, which compare it as a label. start_run's flow lookup will most likely refuse it, but the queue's own boundary check is weaker than the ticket says - use _NAME.fullmatch(name). (no rule)
3. minor stepper/ui/runs.py (tick/_launch/_follow): start() (a Popen plus a flow lookup) and the find/read_run directory scans all run while self._lock is held. submit, snapshot and active from request threads wait behind that disk work on every tick. Correct, but slow with many running jobs - do the slow calls outside the lock, as stop() does with the kill. (no rule)
4. minor stepper/ui/runs.py (stop): a job whose process has already exited but has not yet been ticked is marked "stopped", and _kill_tree returns at once. A finished run is then reported as stopped, and the status read_run would have given is lost. Poll first, and leave the job to the next tick if it has ended. Also, run_id is looked up once right after the kill, so it is None when the child had not opened its folder - the page cannot link the partial report then. (rule: docs/statuses-and-exit-codes.md: a run's real status must not be replaced by a different one)
5. minor stepper/ui/runs.py (_prune): it runs only in tick(), so finished jobs that stop() makes (queued jobs stopped, never ticked) can grow past 50 until the next tick. Bounded by max_queued, so harmless. (no rule)

Checked and fine: the kill never runs under the lock; the POSIX path uses killpg(pid) on the child's own group with SIGKILL after 5 s; the taskkill calls carry `# nosec` with a reason; the child's output file is deleted on every end path; snapshot() hides the process and the output path; the job_id comes from secrets.token_hex(8); max_queued counts only queued jobs and nothing is queued on a failed submit; max_parallel is range-checked.

STATUS: fail
EVIDENCE: python3 -m pytest stepper/tests/unit/test_ui_runs.py -q printed "17 passed in 0.93s"; pyrepnix --no-color check printed "Result: healthy - 60 findings (0 new, 60 in baseline, 3 resolved)"; python3 -c "agent_api._NAME.match('flow_a\n')" printed True
REVIEW: FAIL

SPEC
- `python3 -m pytest stepper/tests/unit/test_ui_runs.py -q` passes, with the fakes showing 3 of 5 jobs start and the fourth starts after one ends, a refused start ends `not_started` with its error, and a process that ends with no run folder is `not_started` with the output tail: MET. It printed `17 passed in 0.94s`. The conductor's gate also ran the whole Test command at ce85f70 and passed.
- `stop()` on a queued job never starts it; on a running job it kills a real `sleep` child started in its own session and marks it `stopped`; on an unknown id it answers False: MET. `test_stop_on_a_queued_job...`, `test_stop_on_an_unknown_id...` and `test_stop_on_a_running_job...` are among the 17 passed. The running-job test asserts the child is gone, the state is `stopped`, `run_id` is kept and the output file is deleted.
- `submit(["../x"])` raises `ValueError` and queues nothing; 51 jobs with `max_queued=50` raises `QueueFull` and queues nothing; `max_parallel` 0 and 9 raise `ValueError`; a real `noop_smoke` ends `passed` with a `run_id`: MET. All of these are in the 17 passed (`test_a_malformed_name...`, `test_past_max_queued...`, `test_max_parallel_outside_one_to_eight...[0,9,-1]`, `test_a_real_noop_smoke...`). The queue-full test submits 40, then 11 more, which raises `QueueFull` with 40 left in the queue.
- `pyrepnix check` exits 0 and prints `0 new`: MET (conductor). I also ran `pyrepnix --no-color check`. It printed `Result: healthy — 60 findings (0 new, 60 in baseline, 3 resolved)` and exited 0. The `import subprocess`, `taskkill` and test `sleep` lines carry `# nosec <id> - <reason>`.
- scope: OK. I reviewed `0d3021a..ce85f70`, which is the newest commit touching the ticket, so no later commits were left out. The changed files are `stepper/ui/runs.py`, `stepper/tests/unit/test_ui_runs.py`, and the plan bookkeeping lines in `plans/stepper-ui/learnings.md` and `plans/stepper-ui/map.md`. No routes, stream or CLI flag were added, so nothing the ticket's `Not in this ticket` section rules out is touched.
- test first: OK. Commit `5c7c938` ("07 failing test") came before the implementation, and the new test file fails without `stepper/ui/runs.py` because the import is missing.

Behaviours I checked in the code against the ticket:
- All state sits behind one lock, and the kill in `stop()` runs outside it.
- `stop()` uses SIGTERM to the process group, then SIGKILL after 5 s on POSIX.
- On Windows it uses `taskkill /t /f` with a `terminate()` fallback.
- Only the five public fields are exposed.
- At most 50 finished jobs are kept.
- `max_queued` counts queued jobs only.
- `not_started` carries the last 30 output lines.

Acceptance tests: the failing ones I looked at are `test_interfaces.py` cases `test_post_runs_answers_400...`, `test_twenty_names...`, `test_post_runs_answers_429...` and `test_quit_stops_the_runs_then_exits`. They 404 on the `/runs` and `/quit` HTTP routes, and `test_state_dir...` / `test_read_state...` also fail. Those routes are ticket 08 and the state-file and CLI parts are ticket 09, so they are out of scope here. I found no failing test that covers `RunQueue` itself.

I created no files, and `git status` shows a clean tree.

STATUS: done
EVIDENCE: `python3 -m pytest stepper/tests/unit/test_ui_runs.py -q` printed `17 passed in 0.94s`; `pyrepnix --no-color check` printed `Result: healthy — 60 findings (0 new, 60 in baseline, 3 resolved)` and exited 0.
REVIEW: PASS
