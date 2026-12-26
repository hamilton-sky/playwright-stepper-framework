# Production readiness, Stage A

## The choice that matters most

When a queue runs a job and the run stops halfway, should the queue try again? This plan says the job **fails**, as it already does when a run passes its time limit, so a queue such as Jobatarium retries it. A retry repeats the steps that already ran. The other way is to keep answering normally with `status: incomplete`, and nobody notices unless the caller reads the status.

## Goal

A run that lost part of its evidence is never reported as passed, and a session that fails while starting closes what it had already opened. Each defect is fixed in the same pull request as the test that shows it, so `main` stays green.

This follows [the Stage A prompt](../../docs/production-readiness-stage-a-prompt.md), with one change shammai chose on 2026-12-26: fix each bug together with its test, instead of merging tests that fail until Stages B and C.

## What was checked first

On `main` at f98266f, on Linux:

| Finding | Result |
|---|---|
| Two expected steps, one row | Real: `agent_api._status` returns `passed` |
| Incomplete job report | Real: `mcp_server.job_answer` returns `incomplete` with exit code 1 as a normal answer |
| Failed startup | Real: `SessionSet` never closes an adapter whose `open()` raised. With stand-ins for the browser, a failing `new_context` leaves both the browser and Playwright open |
| Four archive lookup tests | A test problem on Python 3.14: the fixture fakes the refusal by patching `Path.stat`, and 3.14's `Path.is_dir` no longer calls it. With a really locked folder and a normal user, the lookup is right on 3.11 and 3.14 |
| Subprocess and package discovery | No defect found: these tests pass once Stepper and `setuptools` are installed |

## Order

The work comes as three pull requests:

- PR 1: the archive tests on Python 3.14
- PR 2: startup cleanup
- PR 3: evidence

## Done when

1. A run whose summary says two steps and that has one passing row reads `incomplete`, in `read_run` and `list_runs`. Test: `pytest stepper/tests/unit/test_run_tools.py`
2. A run whose `flow.json` has more steps than there are rows, with no failed row, reads `incomplete`. A run that stopped at a failed step still reads `failed`. Same file.
3. These still read as they do today: a complete pass, a complete failed assertion, a step skipped by `when`, a healed run, a run with an `include`, and an older report with no `flow.json` or no `total_steps`. Same file.
4. In job mode, an `incomplete` run is a tool error, and so is a non-zero exit code when no step failed. Both name the run id. A finished run with failed steps is still a normal answer. Test: `pytest stepper/tests/unit/test_job_mode.py`
5. When an adapter's `open()` raises, `SessionSet` closes that adapter once, other open sessions still close, and the caller gets the original error, also when closing fails too. Test: `pytest stepper/tests/unit/test_session_set.py`
6. `WebSession`: a failure at launch, context, page or page patches leaves no owned browser and no Playwright running. A shared browser stays open. Calling `close()` twice is harmless. `ElectronSession`: a failure after attaching disconnects and stops Playwright, and closes none of the app's own windows. Tests: `pytest stepper/tests/unit/test_web_session_startup.py stepper/tests/unit/test_electron_session.py`
7. The archive tests pass on Python 3.11 and 3.14 with their assertions unchanged. Test: `pytest stepper/tests/unit/test_run_flow_attribution.py`
8. CI has a new job, `Unit Tests (Python 3.14)`, and it is green. The `Unit Tests` job keeps its exact name, because `publish.yml` looks for it before a release.
9. `pytest stepper/tests/unit/` has no failures and no new skips on both versions. Each new test for a defect was seen failing before its fix, and the pull request shows that output.

## Files

- `stepper/tests/unit/test_run_flow_attribution.py`: (PR 1) the fixture refuses access in a way that works on both versions. No assertion changes
- `.github/workflows/ci.yml`: (PR 1) the new 3.14 unit job. Protected, so this plan names it
- `stepper/engine/session.py`: (PR 2) close an adapter whose `open()` failed, keep the first error
- `stepper/bootstrap/pipeline.py`: (PR 2) the single-session path in `build_pipeline` opens through the same code
- `stepper/domains/web/session.py`: (PR 2) `close()` can be called twice and after a partial start
- `stepper/tests/unit/test_session_set.py`: (PR 2) line 5
- `stepper/tests/unit/test_web_session_startup.py`: (PR 2) new, line 6, with stand-ins instead of a browser
- `stepper/tests/unit/test_electron_session.py`: (PR 2) line 6, the attached app
- `stepper/agent_api.py`: (PR 3) `_status` compares the rows with the summary and with `flow.json`
- `stepper/mcp_server.py`: (PR 3) `job_answer` refuses incomplete and contradicting runs
- `stepper/tests/unit/test_run_tools.py`: (PR 3) lines 1 to 3
- `stepper/tests/unit/test_job_mode.py`: (PR 3) line 4
- `docs/job-runners.md`: (PR 3) the table of answers in job mode
- `docs/statuses-and-exit-codes.md`: (PR 3) what `incomplete` means
- `CHANGELOG.md`: (PR 2 and PR 3) one entry in each

## Not included

- Saved attempt ids, receipts and finding a lost answer again (Stage B)
- Cancelling a run, process groups, and a parent process that dies (Stage C)
- The read-only policy, release gates and writes (Stages D to F)
- A new status name: `incomplete` already exists in the API, the CLI filter and the UI
- A version bump, so nothing here releases a new Stepper
- Old page, two people at once: no stored format or screen changes. Older reports are read with the new rule, so one that lost rows will now show `incomplete`

## The way chosen

Compare the saved rows with two counts that each run already saves: the summary's total and the planned steps in `flow.json`. The summary alone isn't enough, because it only counts the steps that were recorded.

Rejected: a new "finished" marker file. It would change the report format and need rules for every older report. Stage B can add it with the receipts.
