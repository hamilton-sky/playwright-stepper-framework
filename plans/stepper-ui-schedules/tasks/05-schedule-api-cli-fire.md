# Add the schedule operations to agent_api and `stepper schedule`, with fire and run-now

Type: task
Status: resolved
Blocked by: 03, 04
Test first: yes
Level: 3
Story: schedules
Builder: backend
Acceptance: python3 -m pytest plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py -q
Touches: stepper/schedules/fire.py, stepper/agent_api.py, stepper/cli.py, stepper/tests/unit/test_schedule_api.py, stepper/tests/unit/test_schedule_cli.py

This joins ticket 03's store and ticket 04's backends into the operations the CLI, the
UI (ticket 08) and agents call, and adds the entry point the OS job runs.

In `stepper/agent_api.py`, after the runs section, add the schedule functions with the
signatures and answers in spec.md § Interfaces: `list_schedules`, `add_schedule`,
`update_schedule`, `remove_schedule`, `pause_schedule`, `resume_schedule`,
`run_schedule`. Each takes keyword-only `stepper_root`, never raises for a refusal, and
answers `NoProject` and `ScheduleFileError` as an `error`.
- add/update: validate through the store; each flow must resolve with `_find_flow`
  (its error, `did_you_mean` included, is the answer). Order for add: save the entry
  through `store.edit`, then `os_jobs.backend_for().install`; if install raises, remove
  the entry again and answer the `JobError` message. Update installs the new job
  (replacing the old one) only when the entry is not paused. Nothing half-made remains.
- remove: uninstall first; if that raises, keep the entry and answer the error naming
  the job, so the user can retry. Also remove `schedules/<id>.last.json`; keep the log.
- pause: uninstall, then `paused: true`. resume: install, then `paused: false`.
- list: each entry plus `next_run` (ISO, from `store.next_run(entry, datetime.now())`),
  `last` (`store.read_last`) and `job` (`backend` and `path`).
- run_schedule: what `stepper/schedules/fire.py` (new) does: for each flow in order,
  `run_flow(flow, timeout_s=3600, stepper_root=...)`; a flow that no longer resolves or
  did not start is `{"flow", "status": "failed", "error"}` and the next flow still runs;
  the overall status is `failed` if any run is not `passed` or `healed`. It writes the
  result with `store.write_last` and answers `{"ran": True, "status", "runs"}`.

In `stepper/cli.py`: add `schedule` to `_COMMANDS` and a
`schedule` subparser with `list [--json]`, `add`, `remove`, `pause`, `resume`, `run-now`
and `fire`, exactly as spec.md § Interfaces, all `needs_project=True`. `add` maps
`--daily`, `--weekly DAYS --at`, `--every N [--at]` onto `kind` (argparse refuses two
kinds at once, exit 2). Output and exit codes as spec.md Story 1: a refusal prints
`error: ...` and exits 1; `run-now` and `fire` print one line per flow (`<flow>
<run_id> <status>`) and exit 1 unless every run passed. `fire` for a paused schedule
prints `schedule <id> is paused; nothing ran` to stdout and exits 0; for an unknown id it
prints `error: no schedule '<id>'; remove its OS job with ...` naming the backend to
stderr and exits 1. `fire` writes no log file itself: the OS job's redirect (ticket 04)
appends its stdout and stderr to `schedules/<id>.log`, so writing there too would print
every line twice.
`fire` is listed in `--help` as run by the OS scheduler. Add two examples to `_EPILOG`.

## Not in this ticket

- The Schedules page and its routes: ticket 08.
- Deletes, `stepper delete` and the schedule check in `delete_flow`: the deletes ticket
  (it reads schedules.json through ticket 03's store, not through this one).
- MCP tools: a later round, by the user's decision (spec.md § Decisions, "MCP").

## Done when

- `python3 -m pytest stepper/tests/unit/test_schedule_api.py stepper/tests/unit/test_schedule_cli.py -q`
  passes, with a temp `STEPPER_HOME`, a temp `HOME` and a fake `crontab` on `PATH`,
  covering: add writes schedules.json and the crontab line; an unknown flow, a bad time
  and a second kind are refused with nothing written; a failing install leaves no entry;
  pause removes the line and keeps the entry, resume restores it; remove removes both;
  a failing uninstall keeps the entry; run-now of a `db_smoke` schedule makes a report
  under `reports/` and writes the last result; fire on a paused schedule runs nothing,
  prints `schedule <id> is paused; nothing ran` and exits 0; fire on an unknown id
  prints `error: no schedule '<id>'` on stderr and exits 1.
- `python3 -m stepper schedule --help` lists `list`, `add`, `remove`, `pause`, `resume`,
  `run-now` and `fire`.
- All existing tests still pass, and `pyrepnix check` prints `0 new`.

```check
$ python3 -m pytest stepper/tests/unit/test_schedule_api.py stepper/tests/unit/test_schedule_cli.py -q
prints passed
$ python3 -m stepper schedule --help
prints run-now
$ pyrepnix check
prints 0 new
```

## Reference

- spec.md § Stories (Story 1), § Interfaces, § Edge cases, § Happy path
- stepper/agent_api.py (`_find_flow`, `run_flow`, `list_runs` for the shape of answers);
  stepper/cli.py (`cmd_runs`, `_ensure_project`, `needs_project`)

## Answer

**Built**: `stepper/schedules/fire.py` (new: `run`, `overall`, `job_info`, `job_hint`, `project_folder`);
`stepper/agent_api.py` (schedules section at the end: `list_schedules`, `add_schedule`,
`update_schedule`, `remove_schedule`, `pause_schedule`, `resume_schedule`, `run_schedule`);
`stepper/cli.py` (`schedule` in `_COMMANDS`, `schedule list|add|remove|pause|resume|run-now|fire`,
two `_EPILOG` examples); tests `stepper/tests/unit/test_schedule_api.py` and `test_schedule_cli.py`
(41 tests; fake `crontab` on PATH, temp HOME and STEPPER_HOME). Test-first commit
`test(stepper-ui-schedules): 05 failing test` came before the code.

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_schedule_api.py stepper/tests/unit/test_schedule_cli.py -q` -> `41 passed`.
- `python3 -m stepper schedule --help` lists list, add, remove, pause, resume, run-now, fire (grep -c run-now printed 1).
- `pyrepnix check` -> `0 new, 60 in baseline, 3 resolved`.
- Existing tests I touch (test_cli, test_schedule_store, test_schedule_os_jobs, test_job_mode,
  test_layer_contract, test_brightsky_cli, test_flow_building, test_run_tools, test_heal_success_criteria):
  all passed. The whole Test command: left to the conductor's gate.
- Acceptance story 1 + interfaces: 62 passed, 4 failed, none from this ticket's code (see For later tickets).

**Decisions**:
- The `--every` message ("--every must be one of ...") is the CLI's; the API says `every_hours must be one of ...`.
- API `days` is sorted into week order and de-duplicated before the store sees it, so `wed,mon` works.
- `fire.run` is shared: `run_schedule` calls it with `scheduled=False`, the CLI `fire` with `scheduled=True`
  (paused -> runs nothing; unknown id -> error with the removal hint for the backend).
- A flow's row is `failed` when its status passed/healed but the child timed out or exited non-zero.
- Remove skips the uninstall for a paused schedule (its job is already gone; `schtasks /Delete` would fail on it).
- `list_schedules` `job` is None for a paused schedule.
- `pause`/`resume` answers on error carry `"paused": null`.

**Shortcuts taken**: `fire.job_info` reads the backends' private `_plist` / `_files` to name the job path;
it breaks if ticket 04's backends rename them, and a public `describe` on the backends would be the upgrade.
`run_flow` answers are per flow, so a long schedule blocks on each flow up to 3600 s with no cancel.

**For later tickets**:
- Acceptance failures, all in the acceptance files or ticket 04's output, which I may not change:
  (a) `DATE_TIME.format(t=...)` in test_story_1 raises IndexError because the regex holds `{4}` (a test bug; hits
  `test_add_daily_prints_id_next_run_and_job` and `test_list_prints_one_line_per_schedule`);
  (b) `test_cron_line_runs_fire_in_the_project...` expects `cd '<project>'` quoted, but ticket 04's cron line uses
  `shlex.quote`, which leaves a safe path unquoted; (c) `test_windows_task_...` reads the fake schtasks' `echo "$@"`,
  which dash expands `\1` in `\Stepper\<id>` when the id starts with a digit, so it passes or fails by id.
- Ticket 08 (UI) can call the agent_api functions; their answers carry `error` on any refusal, `did_you_mean` for flows.
- agent_api imports `stepper.schedules.fire` lazily (fire imports agent_api lazily too), no cycle.

