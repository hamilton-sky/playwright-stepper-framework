# Production readiness, Stage B

## The choice that matters most

A queue or an AI agent asks for a run, and the answer gets lost on the way back. It asks again. What should Stepper do?

This plan says: if both requests carry the same **request id**, Stepper runs the flow **once** and gives the second request the first run's answer. If that first run stopped halfway, the second request is refused, and a new id is needed to run again. So a retry can't repeat steps that already acted. The caller chooses the id, and without one nothing changes.

The other way is to run again every time, as today, and leave it to the caller to find out what the first run did.

## Goal

You can believe what Stepper says about a run, also after a crash, and you can get a lost answer back without running the flow again.

This is step B of [the production readiness plan](../../docs/production-readiness.md). It builds on [Stage A](production-readiness-stage-a.md), which is merged.

## What was checked first

On `main` at d559be6, on Linux with Python 3.11, with real `stepper run` processes and faults put in on purpose:

| What went wrong | What Stepper says today |
|---|---|
| The process was killed after the summary was written, before the step results | `passed`, in `run_flow`, `read_run` and `list_runs`. Only job mode notices, from the exit code |
| Closing the session failed after the last step, exit code 1 | The same: `passed`, and the exit code is not in the report |
| The disk was full when the run saved its tag (`launch.json`) | "the run did not start", although every step ran and its report says `passed` |
| One damaged `summary.json` or `results.json` | `list_runs` raises an error, so not one run is listed |
| A step row with no status | `passed` |
| The answer was lost | No way to ask for it: the tag that links a request to its run stays inside Stepper |

## Order

The work comes as two pull requests. Each defect is fixed together with the test that shows it.

- PR 1: believe the report
- PR 2: find a lost answer

## Done when

1. (PR 1) A new run writes `finished.json` last, after its sessions are closed. A run killed before that reads `incomplete` in `read_run`, `list_runs` and the UI, even when every step passed. The test kills a real process. Test: `pytest stepper/tests/unit/test_run_finished.py`
2. (PR 1) When something fails after the last step, such as closing the browser, a run whose steps all passed reads `incomplete`, and `problem` says what failed, with secrets hidden. A run with a failed step still reads `failed`, with its step errors unchanged. Same file.
3. (PR 1) A run started by `run_flow` or the UI that can't save its tag stops before its first step and exits with an error. So "the run did not start" is only said when no step ran. Test: `pytest stepper/tests/unit/test_run_progress.py`
4. (PR 1) A damaged, empty or wrongly shaped report file makes that one run `incomplete`. `list_runs` and `run_summary` still answer for the others. A row with a missing or unknown status is never counted as passed. Test: `pytest stepper/tests/unit/test_run_tools.py`
5. (PR 1) Reports from before this change read exactly as they do now, because only new summaries say that `finished.json` must exist. The run page no longer says "there is no summary" when there is one. Tests: `pytest stepper/tests/unit/test_run_tools.py stepper/tests/unit/test_ui_pages.py`
6. (PR 2) `read_run(request_id=...)` finds the run of a request whose answer was lost, also after the server restarted. It says `running: true` while the run is still going. An unknown id, and a request that has no run folder yet, each get their own clear answer. Test: `pytest stepper/tests/unit/test_run_requests.py`
7. (PR 2) The same request id sent twice, also at the same moment, starts one run. When the first run has finished, the second request gets its report with `repeated: true`. When it is still running or `incomplete`, the second request is refused with the run id, which is a tool error in job mode. Tests: the same file and `pytest stepper/tests/unit/test_job_mode.py`
8. (PR 2) The same id with another flow, other variables or other settings is refused. So is an id that isn't 8 to 64 letters, digits, `-` or `_`. If the request can't be saved, nothing starts. If the run never opened its folder, the id can be used again. Same file.
9. (PR 2) Without a request id, `run_flow`, `read_run` and job mode answer as they do after PR 1. Test: the existing cases in `test_run_tools.py`, `test_job_mode.py` and `test_run_flow_attribution.py`
10. After each pull request, `pytest stepper/tests/unit/` has no failures and no new skips on Python 3.11 and 3.14. Each test for a defect was seen failing before its fix, and the pull request shows that output.

## Files

- `stepper/engine/reporter/run_report_reporter.py`: (PR 1) stop when the tag can't be saved, mark new summaries, write `finished.json`
- `stepper/bootstrap/pipeline.py`: (PR 1) write `finished.json` once the sessions are closed, with the problem if there was one
- `stepper/agent_api.py`: (PR 1) read `finished.json` and damaged files. (PR 2) `request_id` in `run_flow` and `read_run`, and `running`
- `stepper/ui/templates/run.html`: (PR 1) say why a run is unfinished
- `stepper/run_requests.py`: (PR 2) new, saves which request started which run
- `stepper/mcp_server.py`: (PR 2) `request_id` in both tools, and the refusals in job mode
- `stepper/tests/unit/test_run_finished.py`: (PR 1) new, lines 1 and 2
- `stepper/tests/unit/test_run_progress.py`: (PR 1) line 3
- `stepper/tests/unit/test_run_tools.py`: (PR 1) lines 4 and 5
- `stepper/tests/unit/test_ui_pages.py`: (PR 1) line 5
- `stepper/tests/unit/test_run_requests.py`: (PR 2) new, lines 6 to 8
- `stepper/tests/unit/test_job_mode.py`: (PR 2) line 7
- `docs/statuses-and-exit-codes.md`: (PR 1) what `incomplete` and `problem` mean
- `docs/job-runners.md`: (PR 2) how a queue uses a request id
- `stepper/book/chapters/start-here.md`: (PR 2) one line on request ids, for agents
- `CHANGELOG.md`: (PR 1 and PR 2) one entry in each

## What is stored

- **New files only.** `finished.json` in a run's folder, and one small file per request in `reports/.requests/`. No existing report is changed or converted, so there is no script to run.
- **What a request file holds:** the request id, the flow's name, the run's tag, the time, and a salted hash of what was asked. Never a variable's value. Its file name is made from a hash of the id, so an id can't point outside the folder.
- **How long:** 30 days, removed when a later request is saved. After that, the same id would start a new run.
- **The way back:** an older Stepper ignores both kinds of file, so going back needs no clean-up. It would again say `passed` for the runs in the table above.

## Not included

- Cancelling a run, stopping the browser processes a timeout leaves behind, and a server that dies while its run goes on (Stage C). Until then, `running: true` shows such a run
- The read-only policy, limits on report size and number, release gates and writes (Stages D to F)
- A request id for `stepper run`, schedules and the UI: whoever starts those sees the run itself
- Protection against a power cut in the middle of a write. A half-written `finished.json` reads as `incomplete`
- A version bump, so nothing here releases a new Stepper
- Old page: a report page opened while a run is going shows what was saved then, as today

## The way chosen

One file written last proves that a run came to its end. Every reader checks the same file, so the UI, the command line and the agent tools can't disagree.

Rejected: letting `run_flow` add the exit code to the report. It is a smaller change, but runs started from the command line have no `run_flow`, and a server that dies would never write it.

Rejected: a separate set of words for lifecycle, verdict and evidence, as the readiness plan suggests. `status`, `problem` and `running` say the same with one word that exists and two new ones.
