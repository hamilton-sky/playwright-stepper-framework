# Write each finished step to progress.jsonl and let read_run fall back to it

Type: task
Status: resolved
Blocked by: 01
Test first: yes
Level: 3
Acceptance: python3 -m pytest plans/stepper-ui/acceptance/test_story_1_live_steps_survive_an_unfinished_run.py -q
Touches: stepper/engine/reporter/run_report_reporter.py, stepper/agent_api.py, stepper/tests/unit/test_run_progress.py

Level 3: it changes `RunReportReporter.discard()`, which runs `shutil.rmtree` on a run
folder, so a mistake here deletes a report. The reviewer probes what the new rule removes.

Today a run's steps reach disk only in `finish_suite()`, as `results.json`. A run that is
still going, crashed or was killed shows no steps. The live page (ticket 08) and any
reader of an unfinished run need them as they happen.

**Engine, `stepper/engine/reporter/run_report_reporter.py`**
- Pull the per-step dict that `finish_suite()` builds inline (the list comprehension that
  makes `step_results`) into one module-level helper, e.g. `step_row(num, result) -> dict`,
  and use it in both places, so `progress.jsonl` and `results.json` rows can never drift.
- `record_step()` appends `json.dumps(step_row(...))` plus a newline to
  `<run dir>/progress.jsonl`, opened in append mode, UTF-8, and flushed per line. When no
  run directory exists yet (`self.manager.current_test_dir is None`) it writes nothing. An
  `OSError` while writing is logged and never fails the run.
- `open()` writes `<run dir>/launch.json` = `{"tag": <value>}` when the environment holds
  `STEPPER_RUN_TAG` and the value is exactly 32 lowercase hex characters; any other value is
  ignored. Ticket 03 sets it.
- `discard()` must still remove a folder that holds nothing but `launch.json` (a run refused
  before it started); today it keeps any folder with a file in it. Widen its rule by exactly
  that one file and no more: it removes the folder only when `_start_time` is None (as
  today) and every file under it is the top-level regular file `launch.json` (not a
  symlink). Any other file anywhere in the folder (a `progress.jsonl`, a screenshot, a log,
  a `launch.json` in a subfolder) keeps the whole folder, as today.

**`stepper/agent_api.py`**
- In `_run_row()` and `read_run()`: when `results.json` is missing or unreadable, take the
  steps from `progress.jsonl` (one JSON object per line; skip a line that does not parse,
  e.g. a half-written last line). The status stays as `_status()` decides it: no
  `summary.json` is `incomplete`. A finished run still reads `results.json` only.
- Remove the three unused function-level imports at the top of `run_flow()` (`os`,
  `subprocess`, `sys`; ruff F401). They are baselined findings, and this ticket's edits above
  them would move their lines and fail `pyrepnix check` as new findings.
- The same edits move two baselined bandit LOW findings in `_run_flow_process()`: B404 on
  its `import subprocess` and B603 on its `subprocess.run(...)`. With every severity counting
  (spec.md § Decisions, "Every severity counts") they would print as new and fail the gate.
  Put `# nosec B404 - <reason>` and `# nosec B603 - <reason>` on those two lines (reasons
  such as "runs this package's own CLI as a child" and "argv list, no shell; the target is
  a validated flow name"). Measured on a scratch copy: with both, `pyrepnix check` prints
  `0 new` and exits 0 (map.md § Decisions so far).

Tests go in a new file, `stepper/tests/unit/test_run_progress.py` (new), not in
`test_run_report_reporter.py` or `test_run_tools.py`: both hold baselined bandit findings
whose lines would move.

## Not in this ticket

- Starting a run without waiting, and `find_run`: ticket 03.
- A `running` status: the UI's queue knows which runs are going (ticket 07); `agent_api`
  keeps `incomplete`.

## Done when

- `python3 -m pytest stepper/tests/unit/test_run_progress.py -q` passes, showing: a reporter
  that records two steps leaves two lines in `progress.jsonl` equal to the two rows
  `results.json` gets after `finish_suite()`; with `STEPPER_RUN_TAG` set to 32 hex characters
  `open()` writes `launch.json`, with `../x` or 31 characters it does not; `discard()`
  removes a folder holding only `launch.json`, and keeps a folder holding `launch.json` plus
  any one other file (a `progress.jsonl`, a PNG under the run's screenshots folder, a
  run log under its logs folder; each written by the test), a folder
  whose `launch.json` is a symlink, and any folder once `start_suite()` has run.
- In the same file: `read_run` on a folder with `progress.jsonl` (two good lines and a
  truncated third) and no `results.json` answers status `incomplete`, `total_steps` 2 and
  both steps; `list_runs` counts the same.
- All existing tests still pass: `python3 -m pytest stepper/tests/unit/test_run_tools.py stepper/tests/unit/test_run_report_reporter.py stepper/tests/unit/test_job_mode.py -q`.
- `pyrepnix check` exits 0 and prints `0 new` (every severity counts; map.md § Decisions so far).

```check
$ python3 -m pytest stepper/tests/unit/test_run_progress.py -q
prints passed
$ python3 -m pytest stepper/tests/unit/test_run_tools.py stepper/tests/unit/test_run_report_reporter.py stepper/tests/unit/test_job_mode.py -q
prints passed
$ pyrepnix --no-color check
prints 0 new
```

## Reference

- spec.md § Stories, Story 1; § Interfaces ("Run folder files")
- `stepper/engine/runner/step_runner.py` — the three `record_step` calls (read-only)
- `stepper/main.py` — `resolve_screenshots_dir()` calls `open()` before the first step (read-only)

## Answer

**Built**: `stepper/engine/reporter/run_report_reporter.py` (module-level `step_row`, used by `finish_suite()` and `record_step()`; `open()` writes `launch.json`; `discard()` rule widened), `stepper/agent_api.py` (`_run_steps` shared by `_run_row` and `read_run`; unused imports removed from `run_flow`; two `# nosec` comments), `stepper/tests/unit/test_run_progress.py` (new, 18 tests).

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_run_progress.py -q`: passed (failed 5 of 18 at the test-only commit 6fbef44).
- `python3 -m pytest stepper/tests/unit/test_run_tools.py stepper/tests/unit/test_run_report_reporter.py stepper/tests/unit/test_job_mode.py stepper/tests/unit/test_run_progress.py -q`: 90 passed.
- `pyrepnix --no-color check`: exit 0, "0 new, 60 in baseline, 3 resolved".

**Decisions**: `launch.json` is written only when `open()` creates the folder (a repeat `open()` does not rewrite it). `discard()` treats symlinks as files, so a symlinked `launch.json` keeps the folder. `_run_steps` falls back when `results.json` is missing or unreadable (not a dict).

**Shortcuts taken**: none.

**For later tickets**: `progress.jsonl` rows are bare step rows (no `test_id` wrapper). Run `pyrepnix check` after any edit in `agent_api.py`: line moves make baselined findings new.
