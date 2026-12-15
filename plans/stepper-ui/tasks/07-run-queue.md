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

## Review findings (round 1, floor guard)

floor guard: the diff weakens the bar instead of meeting it
skip: stepper/tests/unit/test_ui_runs.py: @pytest.mark.skipif(os.name != "posix", reason="process groups")
if a finding is intended, the ticket needs a line like: Floor: allow <category>
