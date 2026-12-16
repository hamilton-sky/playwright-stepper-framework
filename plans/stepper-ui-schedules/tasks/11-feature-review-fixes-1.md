# Fix the findings of the feature review, round 1

Type: task
Status: resolved
Blocked by: —
Test first: no
Level: 2
Check: none the feature review that follows checks these fixes

The review of the whole feature (from commit 4429a5e27071e5963850223879ad607b52e590e0) failed. Fix each finding below that is a blocker or a major, in the files it names. A minor is optional. If a finding is wrong, say why in the Answer instead.

## Not in this ticket

- Anything the findings do not name.

## Done when

- Every blocker and major finding below is fixed, or the Answer says why it stays.
- commands.md's Test command passes.

## Findings

> FEATURE
> - tickets met: 10 (check block: unit suite 3033 passed, 1 skipped, 1 deselected; `pyrepnix check` 0 new, 60 in baseline; `schedule --help` prints run-now) | NOT MET: none found. The bullet "the Answer holds each step's command and output" needs the ticket's Answer, which I was told not to read, so I did not judge it. I re-ran the acceptance suite myself: 166 passed. That covers bar items 1 to 4 against fake crontab and launchctl, so no real scheduler was touched. Tickets 02 to 08 were not re-judged.
> 1. major stepper/schedules/os_jobs.py SchtasksBackend.uninstall (ticket 04, used by 05's remove_schedule and pause_schedule): `schtasks /Delete` runs with check=True, so a task already gone (the user deleted it in Task Scheduler, or an earlier removal half-finished) raises JobError. remove_schedule then keeps the entry "so the user can retry", and every retry fails the same way. The .cmd and .xml are never deleted, and pause fails too. cron and launchd uninstall are idempotent, so only Windows gets stuck, and the only exit is hand-editing schedules.json. This was raised in the 04 follow-ups and never fixed. - Treat a missing task as success: if /Delete fails, run `schtasks /Query /TN <task>` and treat a failing query as "absent". Do not match on locale-dependent text. Still delete the .cmd and .xml. Add a test with a fake schtasks whose /Delete fails and whose /Query fails. (rule: docs/statuses-and-exit-codes.md: a step that did not act is not a pass; here an operation that cannot succeed must not trap the user. Otherwise no rule.)
> 2. minor stepper/agent_api.py (ticket 05): list_schedules, add_schedule, update_schedule, remove_schedule, pause_schedule, resume_schedule and run_schedule take `stepper_root` as the spec requires, but find the project through `fire.project_folder()` (the environment). add_schedule and update_schedule use `root` only to resolve flows, and the rest ignore it. The UI passes `stepper_root`, so a caller with a custom root gets a different project for schedules than for runs and deletes. - Resolve the project from `stepper_root`, as `_reports(root)` does, or drop the parameter where it is unused. (no rule)
> 3. minor stepper/ui/app.py (ticket 08): edit_schedule_page and delete_schedule_route call `next(...)` on a second read of schedules.json after `_no_such_schedule`. If the schedule is removed in between (CLI, cron-side edit), StopIteration gives a 500 instead of a 404. - Use `next(..., None)` and return the 404, or look the row up once. (no rule)
> 4. minor stepper/bootstrap/pipeline.py (run ~L848, run_data_rows ~L1020) and stepper/brightsky/executor.py (~L388) (ticket 02): `build_session_set(prepared)` is called after prepare_run has taken run.lock but outside the try/finally that calls close_run. If a session constructor raises, the lock is held until the process exits. This matters for BrightSky's long-lived process: the folder reads as running, so it cannot be deleted. - Move the call inside the try, or call `prepared.test_reporter.release()` on that path. (rule: CLAUDE.md: a step must not report work it did not do; ticket text: every prepare_run caller must release the lock)
> 5. minor stepper/agent_api.py _set_paused (ticket 05): pause uninstalls the job, then edits the store. If the edit raises, the job is gone but the entry still reads unpaused, and the page shows a next run that will not happen. Resume rolls back; pause does not. - Reinstall in the except branch of the pause path. (rule: CLAUDE.md: a step must not report success it did not achieve)
> 6. minor stepper/schedules/os_jobs.py CronBackend.install and uninstall (ticket 04): the crontab read-modify-write holds no lock. A UI add and a CLI add at the same moment can drop one line. - Serialise the calls with the store's lock. (no rule)
> 7. minor docs/schedules.md lines 26 and 65, docs/ui.md line 183 (ticket 09): the earlier story review flagged these three and they are still wrong. (a) weekly days "in week order" reads as if Stepper sorts them, but store.py refuses a list not in week order and refuses duplicates. (b) The `.log` row says "macOS and Linux" only, but the Windows .cmd appends to the same schedules/<id>.log. (c) The refusal table lists a symbolic link only for flows (403); a run or screenshot reached through a symlink gives 400 (`invalid`). - Fix the three lines. (rule: docs/ui.md: the doc must match the routes' real responses)
> 8. minor stepper/ui/app.py delete_run_route, delete_screenshot_route, delete_flow_route and delete_reports (ticket 07): the confirmation page appears for an unknown run, screenshot or flow, and the 404 only comes after Delete is pressed. A shipped flow also gets a "Delete flow?" page before the 403. - Check the item first and answer 404 or 403 straight away. (no rule)
>
> Open question for the fix ticket (finding 8): spec Story 3 says "Every delete first shows a confirmation page", and the 07 follow-up says to leave the ordering as is unless the designer wants it. Option A is to validate before showing the page, so refusals are shown at once. Option B is to keep today's behaviour.
>
> STATUS: fail
> EVIDENCE: `python3 -m pytest stepper/tests/unit/ -q --deselect ".../SKILL.md]"` printed "3033 passed, 1 skipped, 1 deselected in 79.35s"; `pyrepnix check` printed "60 findings (0 new, 60 in baseline, 3 resolved)"; `python3 -m pytest plans/stepper-ui-schedules/acceptance -q` printed "166 passed"; `python3 -m stepper schedule --help | grep -c run-now` printed 1. `git status --short` printed nothing before or after, and I left no files behind.
> REVIEW: FAIL

## Answer

**Built**: `stepper/schedules/os_jobs.py` (F1, F6), `stepper/agent_api.py` (F2, F5, `dry_run` for F8), `stepper/ui/app.py` (F3, F8), `stepper/bootstrap/pipeline.py` (F4), `docs/schedules.md`, `docs/ui.md` (F7), and tests in test_schedule_os_jobs.py, test_schedule_api.py, test_ui_deletes.py, test_ui_schedules.py, test_run_lock.py.

**Proof**:
- `python3 -m pytest stepper/tests/unit/ -q --deselect ...SKILL.md]` printed `3041 passed, 1 skipped, 1 deselected` (my own run; the conductor's gate runs it too).
- `python3 -m pytest plans/stepper-ui-schedules/acceptance -q` printed `166 passed`.
- `pyrepnix check` printed `60 findings (0 new, 60 in baseline, 3 resolved)`; `python3 -m compileall -q stepper poms` printed nothing (exit 0).

**Review fixes**:
1. Windows uninstall: if `/Delete` fails, `/Query /TN` decides; a failing query means "absent" and the `.cmd`/`.xml` are still removed; a query that succeeds raises JobError with the delete's output. Tests: fake schtasks with failing `/Delete` and failing `/Query` (gone) and with a present task (still fails).
2. `_schedule_answer` takes the caller's `stepper_root`: the environment's project for the real package root (same test as `reports_dir`), the given folder otherwise. All seven functions pass it. Test: `list_schedules(stepper_root=other)` reports `other/schedules.json`.
3. Both `next(...)` calls in app.py (edit page, delete confirm) use `next(..., None)` and return 404. Test removes the schedule between the two reads.
4. Fixed at the source: `build_session_set` releases the run lock when a session constructor raises, then re-raises. That covers `run` (~L848), `run_data_rows` (~L1020), `brightsky/executor.py` (~L388) and the docstring example at L820 (which is documentation, not a caller), with no change to those four places. Test: a raising constructor leaves `run.lock` free.
5. Pause: when `store.edit` fails the job is installed again, mirroring resume. Test included.
6. `CronBackend.install` and `uninstall` hold `schedules.lock` (the store's lock) around the crontab read and rewrite; a lock that cannot be taken in `store.LOCK_WAIT_S` is a JobError. No call site is inside `store.edit`, so there is no re-entry. Test holds the lock and expects a refusal with no crontab call.
7. Docs fixed: weekly days must be in week order and unique, or the schedule is refused; the `.log` row says Windows's `.cmd` appends to it too; the ui.md refusal table gives a symlinked flow as 403 and a run or screenshot behind a symlink as 400.
8. Option A done. `delete_run`, `delete_screenshot` and `delete_flow` got a keyword-only `dry_run=False` that runs every check and deletes nothing. The four UI delete routes call it before showing the confirmation page and answer 400/403/404/409 at once; deletable items still get the confirmation page. For `/reports/delete` the page shows if any chosen run can be deleted; if all are refused, the refusal comes straight away. No existing test and no acceptance test conflicted, so Option B was not needed and no existing test was changed. Added `test_a_refusal_comes_before_the_confirmation_page`; docs/ui.md notes the ordering.

**Decisions**: refusals other than 404/403 (400, running 409, in-use 409) also come before the confirmation page, since the same dry run finds them. The Windows rollback on a failed pause install can raise JobError, which `_schedule_answer` turns into an error answer.

**Shortcuts taken**: none.

**For later tickets**: none.
