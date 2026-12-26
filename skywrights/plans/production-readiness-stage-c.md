# Production readiness, Stage C

## The choice that matters most

A run is going, and whoever asked for it disappears: the AI agent disconnects, the queue's worker dies, or the UI crashes. What should happen to the run?

This plan says: the run **stops**. It starts no new step, closes its browser, and its report says it was stopped. After 5 seconds, whatever is left is ended by force. So nothing keeps clicking when nobody is there to see it.

What it costs: today a run often finishes after its caller disconnects, and with a request id you can fetch that answer later. After this change, a lost connection stops the run. The same request id is then refused, with the run's id, because some steps may already have acted. A run that had finished before the connection was lost can still be fetched, as today.

The other way is to let a run with a request id go on without its caller. It loses fewer runs, but a run nobody can stop would stay possible.

## Goal

You can stop a run and trust that it stopped: no more steps, no browser left behind, and a report that says what happened. The same goes for a run whose caller is gone.

This is step C of [the production readiness plan](../../docs/production-readiness.md). Its first half, cleaning up when a start fails, was done in [Stage A](production-readiness-stage-a.md).

## What was checked first

On `main` at 5639222, on Linux with Python 3.11 and a real Chromium. The flow opens a page, waits 12 seconds and opens a second page. It was interrupted during the wait.

| What happened during the wait | What Stepper does today |
|---|---|
| The agent cancelled its `run_flow` call | The run went on, opened the second page and reads `passed` |
| The agent closed the connection | The same. The server stayed alive until the run was done |
| The server was killed, or told to end | The run and its browser went on for the rest of the wait, then broke with `BrokenPipeError` |
| The program that called `start_run`, as the UI does, was killed | The run went on, opened the second page and reads `passed` |
| The time limit of `run_flow` was reached | The run and its browser were gone at once, but by force: no summary, and nothing in the report says it was stopped |
| `stepper run` was told to end (SIGTERM) | The same |
| Ctrl-C on `stepper run` | It closed cleanly. The report gives the reason as `CancelledError` |

The fix below was tried in a throwaway copy. The run and its browser were gone within a second in the cancel, disconnect, killed-server and SIGTERM cases, the second page was never opened, and `finished.json` was written. Cancel and disconnect worked with both supported generations of the `mcp` package (1.30 and 2.4). It has not been tried on Windows or macOS.

## Order

The work comes as two pull requests. Each defect is fixed together with the test that shows it.

- PR 1: a run that is told to stop closes itself
- PR 2: a run stops when its caller cancels or is gone

## Done when

1. (PR 1) `stepper run` that gets SIGTERM or Ctrl-C starts no new step, closes its sessions and writes `finished.json`. The report reads `incomplete`, and `problem` says in plain words that the run was stopped. It exits with 143 or 130. Also when it is stopped while a session is still opening, or between two tries of a step. Test: `pytest stepper/tests/unit/test_run_stop.py`
2. (PR 1) A run that reaches the time limit of `run_flow` is stopped the same way, and its report keeps the steps that ran. If it hasn't ended after 5 seconds, for example because a step is stuck, it is ended by force with everything it started. A test process the run started is gone, and a neighbouring process still lives. Same file.
3. (PR 1) Ctrl-C in a program that waits in `run_flow`, such as `stepper schedule run-now`, still stops the run. Same file.
4. (PR 1) A run that prints 50 MB does not fill the caller's memory: `output_tail` still holds the last 30 lines, and only the end of the output is read. Same file.
5. (PR 2) Cancelling a `run_flow` call, or closing the connection, stops the run as in line 1. The server still answers other calls after a cancel. Test, with a real server process: `pytest stepper/tests/unit/test_mcp_cancel.py`
6. (PR 2) When the process that started a run is killed, the run stops itself within 6 seconds, also when a step is stuck. This holds for the MCP server, job mode, schedules and the UI. Test: `pytest stepper/tests/unit/test_run_stop.py`
7. (PR 2) After a stop, the same request id is refused with the run's id and runs nothing. A run that finished before the connection was lost is still found. Test: `pytest stepper/tests/unit/test_run_requests.py`
8. (PR 2) Stop in the UI uses the same way to stop, also on Windows, where today it only ends by force. Test: `pytest stepper/tests/unit/test_ui_runs.py`
9. A run started by hand with `stepper run` needs no caller: with its input closed or in the background it runs to its end. A run nobody stops reports exactly as it does now, and an attached Electron app is left open. Tests: `test_run_stop.py` and the existing `test_start_run.py`, `test_job_mode.py` and `test_electron_session.py`
10. After each pull request, `pytest stepper/tests/unit/` has no failures and no new skips on Python 3.11 and 3.14, and the Windows job is green. Each test for a defect was seen failing before its fix. The table above is run again with a real Chromium, and the pull request shows both outputs.

## Files

- `stepper/run_process.py`: (PR 1) new, starts a run in its own process group, waits, and stops it with everything it started. (PR 2) the open pipe that tells the run its caller is there
- `stepper/run_stop.py`: (PR 1) new, the run's own side: turns a request to stop into a clean end. (PR 2) notices that the caller is gone
- `stepper/cli.py`: (PR 1) `stepper run` listens for a stop, and its exit code
- `stepper/bootstrap/pipeline.py`: (PR 1) notes "stopped" as the reason instead of `CancelledError`
- `stepper/engine/reporter/run_report_reporter.py`: (PR 1) the words of that reason
- `stepper/agent_api.py`: (PR 1) `run_flow` uses `run_process.py`. (PR 2) `run_flow` can be told to stop, and `start_run` opens the pipe
- `stepper/engine/interfaces.py`: (PR 1) every step and sub-step checks for a stop before it starts. A flow of quick API or database steps never pauses, so a stop would not reach it
- `stepper/mcp_server.py`: (PR 2) a cancelled or disconnected call stops its run, in plain and job mode
- `stepper/ui/runs.py`: (PR 2) uses `run_process.py` in place of its own `_kill_tree`
- `stepper/tests/unit/test_run_stop.py`: (PR 1) new, lines 1 to 4. (PR 2) lines 6 and 9
- `stepper/tests/unit/test_run_flow_attribution.py`: (PR 1) its fake child replaces the new way to start a run instead of `subprocess.run`. What it expects stays the same
- `stepper/tests/unit/test_mcp_cancel.py`: (PR 2) new, line 5
- `stepper/tests/unit/test_run_requests.py`: (PR 2) line 7
- `stepper/tests/unit/test_ui_runs.py`: (PR 2) line 8. Its tests of `_kill_tree` move to the shared code and expect the same or a cleaner end
- `docs/statuses-and-exit-codes.md`: (PR 1) what a stopped run says, and exit code 143
- `docs/job-runners.md`: (PR 2) what a queue sees when it cancels or disconnects
- `CHANGELOG.md`: (PR 1 and PR 2) one entry in each

## Not included

- A new tool or command to stop a run by its id. Cancelling the call, Stop in the UI and Ctrl-C all stop it
- Undoing what the steps did before the stop. Stepper can't know how
- Protection against a program that leaves the run's process group on purpose, or a machine that loses power. A container has to do that, and the protected mode of Stage D will ask for one
- The read-only policy, limits on report size and number, release gates and writes (Stages D to F)
- A version bump, so nothing here releases a new Stepper
- Stored data: no file format changes. An older Stepper reads these reports
- At the same time: two stops of one run, or a stop as the run ends, count as one. The run's own result wins if it had finished. This is tested with line 2
- Old page: Stop pressed on a run that already ended does nothing, as today

## The way chosen

The caller keeps one end of a pipe open, and the run watches the other end. When the caller stops the run, or dies in any way, the system closes the pipe and the run ends itself. It needs no extra package, and pipes work this way on Linux, macOS and Windows.

One result to know: Python code that calls `start_run` must keep the `process` it gets back. Letting go of it stops the run. In this repo only the UI calls it, and it keeps it.

Rejected: checking every few seconds whether the caller's process id still exists. The system reuses ids, so a run could follow a stranger.

Rejected: only killing by force, as the time limit does today. It is less code, and the browser did go away in the test. But the report then can't say what happened, and nobody is left to do it when the server itself is killed.
