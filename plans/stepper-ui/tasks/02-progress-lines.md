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

**Review fixes** (round 1):
1. major, `record_step` TypeError on a non-JSON output value: now `json.dumps(..., default=str)` like `save_step_results`, and the except catches `(OSError, TypeError, ValueError)`. New test `test_a_non_json_output_value_is_stringified_like_results_json` (failed first at the test-only commit, passes now; compares the progress line with the results.json row).
2. minor, no size cap on progress.jsonl in `_run_steps`: not changed; the ticket does not ask for a cap and it is out of the finding's "major" bar. Upgrade if listings get slow.
3. minor, no change needed.

Proof after fixes: test_run_progress + test_run_tools + test_run_report_reporter + test_job_mode: 91 passed; `pyrepnix --no-color check`: 0 new, exit 0.

## Review findings (round 1, pair review)

QUALITY
1. major stepper/engine/reporter/run_report_reporter.py (record_step): `json.dumps(step_row(...))` has no `default=str`, but `RunReportManager.save_step_results` writes the same rows with `json.dumps(..., default=str)`, and `StepResult.output` is an open `dict`. A step whose output holds a non-JSON value (a Path, datetime, set) now raises TypeError out of `record_step`. The `except OSError` does not catch it. Before this change the same step finished normally and results.json stringified the value. I reproduced it: `record_step` with `output={"p": Path("/x")}` raises "Object of type PosixPath is not JSON serializable". This breaks the ticket's rule that a write problem never fails the run, and it makes progress.jsonl and results.json rows differ (the "can never drift" aim). Change to `json.dumps(..., default=str)` and catch `(OSError, TypeError, ValueError)` with a warning. Add a test with a Path in `output`. (rule: docs/statuses-and-exit-codes.md: the reporter must not turn a passing step into a failure; ticket: "never fails the run")
2. minor stepper/agent_api.py (_run_steps): reads the whole progress.jsonl into memory with no size cap, and `read_run`/`list_runs` call it per run. A run with huge outputs makes every listing slow. Consider a cap on the bytes read. (no rule)
3. minor stepper/engine/reporter/run_report_reporter.py (open): `launch.json` is written only when the folder is created in this call. This matches the ticket and was probed, so no change is needed. (no rule)

Hostile-caller probes (level 3), none a finding: STEPPER_RUN_TAG (anchored `fullmatch` on lowercase hex, so `../x`, 31 or 33 characters, uppercase and the empty string are all ignored; the value goes into JSON content, never into a path). discard() with a symlinked launch.json, a symlink to a directory, a dangling symlink, launch.json in a subfolder, a launch.json that is a directory, and any other file (all kept or handled correctly; `rglob` does not follow directory symlinks; a folder whose entries are all empty directories is still removed, as before). progress.jsonl as a directory (OSError, logged). A half-written or non-dict line in progress.jsonl (skipped by `_run_steps`). A results.json that is not a dict (falls back to progress). The new `# nosec` comments sit on the first line of each call.

Not reviewed: no later commits after 45928e0 touch this ticket. Left no files behind; git status is clean. The Answer section was not read.

STATUS: fail
EVIDENCE: ran a script calling RunReportReporter.record_step with StepResult(output={"p": Path("/x")}); it printed "RAISED TypeError Object of type PosixPath is not JSON serializable". `pyrepnix --no-color check` printed "0 new, 60 in baseline, 3 resolved". `python3 -m pytest stepper/tests/unit/test_run_progress.py -q` printed "18 passed".
REVIEW: FAIL

SPEC
- Done when 1 (test_run_progress.py passes, covering progress lines equal results.json rows, launch.json for 32 hex and not for ../x or 31 chars, discard() cases): MET - `python3 -m pytest stepper/tests/unit/test_run_progress.py -q` printed 18 passed. I read the tests: they cover each listed case (launch.json only removed; progress.jsonl, PNG under screenshots, run.log under logs, subfolder launch.json, symlinked launch.json and post-start_suite all kept). The discard rule in the diff matches the ticket: it removes only when every file or symlink under the folder is the top-level non-symlink launch.json (rule: CLAUDE.md: a step or run must not report or lose what it did not account for; no other rule applies).
- Done when 2 (read_run and list_runs on truncated progress.jsonl give incomplete, total_steps 2, both steps): MET - covered by test_read_run_uses_progress_when_results_are_missing and test_list_runs_counts_the_same, both in the 18 passed above.
- Done when 3 (existing tests still pass): MET - `python3 -m pytest stepper/tests/unit/test_run_tools.py stepper/tests/unit/test_run_report_reporter.py stepper/tests/unit/test_job_mode.py -q` printed 72 passed. The conductor also ran the whole Test command at 45928e0 and it passed (MET (conductor)).
- Done when 4 (pyrepnix check exits 0 and prints 0 new): MET - `pyrepnix --no-color check` printed "Result: healthy - 60 findings (0 new, 60 in baseline, 3 resolved)"; exit status 0.
- acceptance: MET (conductor) - the conductor ran the story 1 acceptance file and it passed.
- scope: OK - range e91ebc1..45928e0 (END is HEAD, no later commits). Code files are stepper/agent_api.py, stepper/engine/reporter/run_report_reporter.py and the new stepper/tests/unit/test_run_progress.py, all in the ticket's Touches. plans/stepper-ui/learnings.md and map.md get one line each, which is ticket bookkeeping. The ticket file itself was held back. The removed os/subprocess/sys imports in run_flow and the two nosec comments are called for by the ticket. Nothing from tickets 03 or 07 (no run-without-waiting, no running status). The stepper/engine/ change imports only stdlib (rule: CLAUDE.md: the engine imports no domain and no site).
- test first: OK - commit 6fbef44 added the failing test, the conductor saw it fail before the code, and the 45928e0 commit made it pass. The discard and read_run tests would fail on the old code (old discard keeps any folder with a file; old read_run reads results.json only).

Level 3 probe of the new discard() rule: it cannot remove more than the old one did. It removes only when start_suite has not run and the only file or symlink under the folder is a real top-level launch.json. A dangling or directory symlink counts as a symlink and keeps the folder. A launch.json that is a directory is not a file, so it is ignored, and rmtree then removes a folder with no files, as the old rule did. No finding. (no rule)

Observation, not a finding: record_step writes a line before finish_suite, and discard() only runs when _start_time is None, so a folder with progress.jsonl cannot be reached by discard() in practice, and the test confirms it would be kept anyway. (no rule)

STATUS: done
EVIDENCE: `python3 -m pytest stepper/tests/unit/test_run_progress.py -q` printed 18 passed; the three existing suites printed 72 passed; `pyrepnix --no-color check` printed "0 new, 60 in baseline, 3 resolved" and exited 0; `git status --short` showed no changes from me.
REVIEW: PASS
