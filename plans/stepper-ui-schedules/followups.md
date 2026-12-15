# Follow-ups: stepper-ui-schedules

What the run left for later: minor findings of passing reviews, the findings a level 2 ticket passed with after 2 review rounds, and Done when checks this host could not pass. Each is a candidate for a cleanup ticket.

## 02-run-lock (left for later)

- 1. minor stepper/bootstrap/pipeline.py (run ~line 849, run_data_rows ~line 1020) and stepper/brightsky/executor.py (~line 390): `build_session_set(prepared)` is called after `prepare_run` has taken the lock but outside the `try/finally` that calls `close_run`. If a domain's session constructor raises, the lock is never released in a long-lived process and the folder reads as running. Move the call inside the `try`, or release on that path. (rule: CLAUDE.md run pipeline / ticket text: "Every caller of prepare_run must release that lock") (pair review)
- 2. minor stepper/engine/reporter/run_lock.py `is_held`: the probe briefly takes the exclusive lock when the file is free. A `hold()` that lands in that window gets OSError, and the reporter then logs a warning and runs with no lock. The window is tiny and the run folder is brand new at that point, so this is unlikely. Worth a comment so ticket 06 does not probe a folder that is still being created. (no rule) (pair review)
- 3. minor stepper/engine/reporter/run_lock.py `hold`: `open(path, "a+b")` follows a symlink at `run.lock`. The run folder is created by the same process just before, so exploitation is unrealistic, but `is_held` and `discard` both refuse symlinks and `hold` does not. Consider `os.open` with `O_NOFOLLOW` on POSIX. (no rule) (pair review)
- 4. minor docs: neither docs/ui.md nor ARCHITECTURE.md mentions `run.lock`. It is a new file in every run folder that other readers of a run folder may see. Document it with ticket 06, which is where it becomes visible to users. (rule: docs/ui.md: no specific rule, just where run folders are described) (pair review)

## 03-schedule-store (left for later)

- 1. minor stepper/schedules/store.py (edit): hold_waiting retries any OSError and then raises TimeoutError, which edit reports as "held by another process" - reword or pre-check writability. (no rule) (pair review)
- 2. minor stepper/schedules/store.py (_write_atomic): no directory fsync after os.replace. (no rule) (pair review)
- 3. minor stepper/schedules/store.py (write_last): result dict not validated. (no rule) (pair review)

## 04-os-job-backends (left for later)

- 1. minor stepper/schedules/os_jobs.py:299-306 (SchtasksBackend.uninstall): `schtasks /Delete` is run with check=True, so a task that is already gone (user deleted it in Task Scheduler) raises JobError and the .cmd/.xml are never removed. cron and launchd uninstall are idempotent. Ticket 05's remove would then be stuck on Windows. Make the missing-task case a no-op (for example, if /Delete fails, run `/Query /TN` and treat a failing query as "absent"; do not match on locale-dependent text) and still delete the files. (no rule) (pair review)
- 2. minor stepper/schedules/os_jobs.py:216-220,288-297: a failed install is not undone. The launchd path deletes the plist, which also destroys a previous good one after bootout has already unloaded it. schtasks leaves the new .cmd/.xml in place. The ticket assigns rollback to ticket 05, so make sure 05 covers both and snapshots the old plist or files first. (no rule) (pair review)
- 3. minor stepper/schedules/os_jobs.py:294: the .cmd is written as UTF-8, but cmd.exe reads it in the OEM code page. A non-ASCII project path (such as a Windows user name with accents) will be mangled and the job will fail with no trace. Add `chcp 65001 >nul` after `@echo off`, or refuse non-ASCII paths on Windows. (no rule) (pair review)
- 4. minor stepper/schedules/os_jobs.py:243,285: SchtasksBackend._files uses store.state_dir(project), which is not made absolute, while job.log and job.cwd are. A relative `project` puts a relative .cmd path into the XML `Command`. Use Path(job.cwd) / "schedules" so every path comes from the same absolute root. (no rule) (pair review)
- 5. minor stepper/schedules/os_jobs.py:165-173: the cron read-modify-write has no lock. Two concurrent installs could drop one another's line. Ticket 05 should serialize calls, for example with the store's lock. (no rule) (pair review)
- 6. minor stepper/tests/unit/test_schedule_os_jobs.py:253-255: the schtasks .cmd is checked only by substring. Nothing asserts the exact lines, the CRLF endings, or that the log redirection is present. Add one equality assertion on the generated text. (no rule) (pair review)
- 7. minor CLAUDE.md (Directory Structure): the stepper/schedules/ package, started in ticket 03, is not in the tree. Add it when the docs ticket lands. (rule: CLAUDE.md: Directory Structure lists each stepper/ package) (pair review)

## 05-schedule-api-cli-fire (left for later)

- 1. minor stepper/agent_api.py _set_paused: pause uninstalls then edits the store; if the edit raises, the job is gone but the entry stays unpaused (resume rolls back, pause does not) - reinstall in the except branch. (rule: CLAUDE.md: a step must not report success it did not achieve) (pair review)
- 2. minor stepper/agent_api.py update_schedule/remove_schedule: entry is read before store.edit with no lock; a concurrent remove leaves an orphan job after update - re-check inside the edit callback. (no rule) (pair review)
- 3. minor stepper/schedules/fire.py run: --every 1 with long flows can overlap runs and overwrite .last.json; removal during a run recreates .last.json - add a per-id lock. (no rule) (pair review)
- 4. minor stepper/schedules/fire.py job_info: uses private backend._plist/_files - expose a public method. (no rule) (pair review)

## 06-deletes-api-cli (left for later)

- 1. minor stepper/agent_api.py (`delete_run`, `delete_flow`): the lock or schedule check and the delete are not atomic. A run can start, or a schedule can be added, between the check and the `rmtree` or `unlink`. This is a narrow window and is not exploitable beyond the user's own project - accept it, or note it in the learnings. (no rule) (pair review)
- 2. minor stepper/agent_api.py (`list_flows`): `_is_own` calls `discovery.components(root)` and resolves each component once per flow row, so a full `list_flows` re-scans the component folders N times. Compute the in-project component paths once per call. The unreadable-flow row also grew to one very long line. (no rule) (pair review)
- 3. minor README.md and CLAUDE.md: neither lists the new `stepper delete` subcommand. CLAUDE.md names the subcommands in its "Directory Structure" section and "Run Commands". Add a line to each. (rule: CLAUDE.md: the subcommand list in the Directory Structure section names every subcommand) (pair review)
- 4. minor stepper/cli.py (`_confirmed_delete`): a declined prompt prints "Nothing deleted." and exits 0. This is defensible and matches the ticket, which only specifies the no-terminal case. Say so in docs/ui.md or the CLI help if scripts could depend on it. (no rule) (pair review)

## 07-ui-deletes (left for later)

- 1. minor stepper/ui/app.py (delete_run_route, delete_screenshot_route, delete_flow_route): the confirmation page is built without checking the item exists, so an unknown id shows "Delete ...?" and only fails with 404 after Confirm - cheap to fix by calling the agent_api check first, but the spec asks for the confirm page without that, so leave it unless the designer wants it. (no rule) (pair review)
- 2. minor stepper/ui/templates/reports.html: "Delete selected" with nothing ticked posts an empty form and lands on a 400 error page rather than a hint; consider disabling it until a box is ticked. (no rule) (pair review)
- 3. minor docs/ui.md: it does not mention the four delete POST routes or the confirmation page; add a line under the routes/"What the token protects" so the doc matches the code. (rule: docs/ui.md: every POST must carry the server's own Origin; the doc is where those routes are listed) (pair review)
- 4. minor stepper/ui/app.py (delete_reports): duplicate "run" fields are de-duplicated before the 1..200 check, which is correct, but a request with more than 200 raw fields hits parse_qsl max_num_fields and yields 400 "could not be used" instead of the "Choose 1 to 200" message; harmless. (pair review)

## 08-ui-schedules-page (left for later)

- 1. minor stepper/ui/app.py (delete_schedule_route and edit_schedule_page): `_no_such_schedule` checks the id exists, then the code reads schedules.json again with `next(...)`. If another process removes the schedule between the two reads (a CLI or MCP `remove_schedule`), `next()` raises StopIteration and the user gets the generic 500 page instead of a 404. Use `next(..., None)` and return 404, or look the row up once. (no rule) (pair review)
- 2. minor stepper/ui/app.py (edit_schedule_page) and stepper/ui/templates/schedule_form.html: when a hand-edited `every_hours` is not one of 1, 2, 3, 4, 6, 8, 12 (say 5), the select has no `selected` option. The browser shows 1, and saving silently changes the schedule from 5 h to 1 h. Add the stored value as an extra option, as `_schedule_form_page` already does for flow names. (no rule) (pair review)
- 3. minor docs/ui.md ("Not here yet", about line 140): it still says schedules "come next" while the page now exists, and the doc's route and security sections do not name the `/schedules` POST routes. Update it here or in the docs ticket, if there is one. (rule: docs/ui.md: every POST needs the cookie and an Origin of the server's own address, so new POST routes belong in that section) (pair review)
- 4. minor stepper/ui/app.py (`_schedule_view`): `last_status` falls back to "failed" for any status not in `_STATUSES`. That is the safe direction, in line with the rule that a step which did not act is never shown as passed, so I make no change request. (rule: docs/statuses-and-exit-codes.md: only `failed` is read as a failure) (pair review)

## story review (left for later)

- 1. minor docs/schedules.md (ticket 09): the "Make one" table says weekly runs "on those days, in week order", which reads as if Stepper sorts them. It does not. store.py refuses a list not in week order (`days ... must be in week order, mon..sun`) and refuses duplicates, and the CLI passes `--weekly` through unchanged, so `--weekly fri,mon` is an error. - Say that days must be listed in week order, each once. (no rule) (feature review)
- 2. minor docs/schedules.md (ticket 09): the "Where things live" row says `schedules/<id>.log` is written on "macOS and Linux; Windows writes its own .cmd and XML beside it". os_jobs.py's Windows `_cmd_text` also appends to the same `schedules/<id>.log` (`>> "<log>" 2>&1`). - Drop the "macOS and Linux" limit and say Windows also writes the `.cmd` and `.xml` there. (no rule) (feature review)
- 3. minor docs/ui.md (ticket 09): the refusal table lists a symbolic link only for flows (403). A run or screenshot reached through a symbolic link is refused as `invalid`, which app.py maps to 400 (agent_api.py `_delete_run_dir`). - Add that case to the 400 row. (no rule) (feature review)
- 1. minor docs/schedules.md "Where things live" table (ticket 09): the row for `schedules/<id>.log` says "(macOS and Linux; Windows writes its own `.cmd` and XML beside it)", which reads as if Windows has no log. stepper/schedules/os_jobs.py:260 has the Windows `.cmd` append to `job.log` (`>> "<log>" 2>&1`), the same `schedules/<id>.log` as the other systems. Change the row to say the log is appended on all three systems, and that Windows also keeps `<id>.cmd` and `<id>.xml` in `schedules/`. (no rule) (feature review)

## 11-feature-review-fixes-1 (left for later)

- 1. minor stepper/schedules/os_jobs.py SchtasksBackend.uninstall: any failing `/Query` is read as "the task is gone", including access denied or a scheduler error. Uninstall then succeeds, the .cmd and .xml are deleted, and remove_schedule drops the entry while a live task may remain. - Prefer a state that cannot be confused with absence, for example accept "gone" only when /Query fails and /Delete's output also says not found, or note the limit in docs/schedules.md. (no rule) (pair review)
- 2. minor stepper/ui/app.py delete_reports: when every selected run is refused for the same reason, only the first run's message is shown (`_refusal(request, checks[0])`), so the others are not named. - Use the mixed-refusal page for any all-refused case with more than one id. (rule: docs/ui.md: refusals are shown with the reason on the page) (pair review)
- 3. minor stepper/schedules/os_jobs.py _table_lock: it uses the private `store._root`. - Expose a public helper in store.py. (no rule) (pair review)
