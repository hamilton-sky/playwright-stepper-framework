# Map: stepper-ui-schedules

## Destination

Flows run on their own at set times — daily, weekly on chosen days, or every N hours —
started by the computer's own scheduler (a launchd LaunchAgent on macOS, a line in the
user's crontab on Linux, a Task Scheduler task on Windows), which runs
`python -m stepper schedule fire <id>` with `STEPPER_HOME` set, so they run with the UI
closed and land in Reports like any run. Schedules live in the project's
`schedules.json` and are managed from a new Schedules page in the UI and from
`stepper schedule list|add|remove|pause|resume|run-now`. The UI, `stepper delete` and the
agent API delete a run report, one screenshot, a flow the user saved, or a schedule, each
after a confirmation, refusing a running run, a shipped flow, a flow a schedule uses, and
any path outside the project's reports and flows.

**The bar.** spec.md § Goal and the bar, run by ticket 10: with temp `HOME` and
`STEPPER_HOME` and a fake `crontab` on `PATH`, `python3 -m stepper schedule add --flow
db_smoke --daily 09:00` writes the schedules.json entry and a crontab line starting
`0 9 * * *` (and, with `Darwin` patched in and a fake `launchctl`, the plist
`~/Library/LaunchAgents/com.stepper.schedule.<id>.plist`); `schedule run-now
<id>` makes a `reports/*_db_smoke_*` folder; `GET /schedules` lists the schedule and its
next run; a confirmed `POST /reports/delete` removes the folder and it leaves `/reports`;
`python3 -m pytest stepper/tests/unit/ -q` (with the commands.md deselect) and
`python3 -m pytest plans/stepper-ui-schedules/acceptance -q` pass; `pyrepnix check`
prints `0 new`.

## How to work this

- See what is ready: `python3 scripts/flow-status.py stepper-ui-schedules`. Take the lowest numbered READY ticket.
- Claim: set `Status: claimed` in the ticket and save before starting.
- Resolve: write the result under `## Answer`, set `Status: resolved`, then add one line to
  Decisions so far below.
- See the graph: `python3 scripts/flow-status.py stepper-ui-schedules --mermaid` (coloured by status, drawn on demand).
- Commands live in `commands.md` (frozen). Lessons live in `learnings.md` (append only).
- Status lives only in the ticket files. This map never repeats it.

## Decisions so far

The user's decisions (brief, Decided, 2026-12-15):

- "Every N hours" takes only 1, 2, 3, 4, 6, 8, 12 (the divisors of 24). Recorded in
  ticket 01, resolved in the plan; spec.md § Decisions carries it.
- MCP tools for schedules and deletes come in a later round, not this plan.

Planning facts from outside the repository, with their sources:

- launchd `StartCalendarInterval` takes a dict or an array of dicts (Minute, Hour,
  Weekday; 0 and 7 are Sunday; a missing key is a wildcard). Unlike cron, launchd starts
  a job missed while the computer slept when it wakes, coalescing missed intervals into
  one. `EnvironmentVariables`, `ProgramArguments`, `StandardOutPath`,
  `StandardErrorPath`, `WorkingDirectory` are plist keys. docs:
  https://opensource.apple.com/source/launchd/launchd-258.1/launchd/src/launchd.plist.5.auto.html
  (an older launchd; current behaviour unverified on a real Mac).
- `launchctl load`/`unload` are listed under "LEGACY SUBCOMMANDS" with "Recommended
  alternative subcommands: bootstrap | bootout | enable | disable"; `gui/<uid>` targets
  the user's login domain. docs: https://keith.github.io/xcode-man-pages/launchctl.1.html
  and https://opensource.apple.com/source/launchd/launchd-442.21/man/launchctl.1.auto.html
- crontab: fields minute hour day-of-month month day-of-week; day-of-week 0–7 with 0 and
  7 Sunday, names like `mon` accepted; a step `*/N` is evaluated within its own field, so
  `0 */5 * * *` is not every 5 hours across midnight; `%` in a command must be escaped as
  `\%`. docs: https://man7.org/linux/man-pages/man5/crontab.5.html
- `crontab -l` writes the user's table to stdout; with no file operand `crontab` reads the
  new table from stdin; exit status 0 on success, >0 on error. docs:
  https://man7.org/linux/man-pages/man1/crontab.1p.html
- With no table, `crontab -l` prints `no crontab for <user>` on stderr and exits with
  its error status (cronie's `list_cmd`: `fprintf(stderr, "no crontab for %s\n",
  User); exit(ERROR_EXIT);` when the spool file is `ENOENT`; any other open error goes
  through `perror`). docs:
  https://github.com/cronie-crond/cronie/blob/master/src/crontab.c (read 2026-12-15).
  Other cron implementations were not checked; one that words it differently makes
  ticket 04 refuse with a `JobError` and write nothing, the safe side.
- `schtasks /create /XML <file> /tn <name>` registers a task from an XML definition;
  `CalendarTrigger` with `ScheduleByDay`, `ScheduleByWeek`/`DaysOfWeek` and a
  `StartBoundary`. docs:
  https://learn.microsoft.com/en-us/Windows/Win32/taskschd/weekly-trigger-example--xml-
- `schtasks /delete /tn <taskname> [/f]` deletes a task; `/f` "suppresses the
  confirmation message". docs:
  https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/schtasks-delete
- A trigger's `Repetition` element holds `Interval` ("the amount of time between each
  restart of the task", `PT1M` to `P31D`, e.g. `PT1H`) and `Duration` ("how long the
  pattern is repeated"); the docs' example of a 1-minute interval over 4 minutes launches
  five times, the last at the end of the duration, so `PT<N>H` over `PT<24-N>H` gives
  exactly 24/N runs a day. docs:
  https://learn.microsoft.com/en-us/windows/win32/taskschd/taskschedulerschema-repetition-triggerbasetype-element,
  https://learn.microsoft.com/en-us/windows/win32/taskschd/taskschedulerschema-interval-repetitiontype-element,
  https://learn.microsoft.com/en-us/windows/win32/taskschd/taskschedulerschema-duration-repetitiontype-element
- `msvcrt.locking(fd, mode, nbytes)` locks `nbytes` from the file's current position;
  with `LK_NBLCK`, "If the bytes cannot be locked, OSError is raised" (no retry, unlike
  `LK_LOCK`, which retries for 10 seconds); `LK_UNLCK` unlocks. So ticket 02 seeks to 0
  and locks 1 byte. docs: https://docs.python.org/3.13/library/msvcrt.html
- `schtasks /Create`: `/TR` is limited to 262 characters; `/TN` to 238; `/F` replaces an
  existing task; HOURLY `/MO` 1–23. docs:
  https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/schtasks-create
- `StartWhenAvailable` (task settings): the Task Scheduler can start the task any time
  after its scheduled time has passed; default false; queued with a delay (default 10
  minutes). docs:
  https://learn.microsoft.com/en-US/windows/win32/taskschd/tasksettings-startwhenavailable
- Unverified, carried as a risk: whether `schtasks /XML` needs a UTF-16 file. The builder
  writes UTF-16 with a BOM and an `encoding="UTF-16"` declaration.

Facts from the code that the plan rests on (checked while planning):

- `LocalOnly` wraps the whole Starlette app (`create_app` passes it in `middleware=`), so
  every new route gets the Host, cookie and Origin checks.
- `discovery.Component.in_project` tells a project flow from a shipped one; a project
  flow's component has `base == "stepper_project"`.
- `agent_api._run_dir` already refuses a run id that is not a run folder name; deletes
  build on it. `agent_api._run_command` holds the child environment logic (STEPPER_HOME,
  PYTHONPATH for a checkout) the OS job command needs too.
- A run's video is written to `reports/<run>/videos/` when the browser context closes,
  after `finish_suite`, so the run lock is released only after `sessions.close_all()`.

## Open questions

None. Both earlier questions (the "every N hours" values and MCP) were answered by the
user in the brief.
02 — run.lock held by RunReportReporter.open(), freed by pipeline.close_run (all three prepare_run callers) and discard(); run_lock has hold/release/is_held/hold_waiting.
03 — stepper/schedules/store.py: validate/load/edit (only writer, under schedules.lock)/next_run/describe/read_last/write_last; days must be in week order; NoProject also for a source checkout with no project.
03 (round 1) — store patterns use fullmatch, every_hours must be an int, label must be printable, edit names a missing project folder.
04 — stepper/schedules/os_jobs.py: backend_for() -> launchd/cron/schtasks with install(entry, project)/uninstall(id, project); JobError and UnsupportedOS; job_command() -> Job(argv, cwd, env, log).
05 — schedule ops in agent_api (save, install, roll back; remove uninstalls first), `stepper schedule` CLI, fire.py runs flows via run_flow and writes only last.json
05 (round 1) — po ruled the 4 story-1 acceptance failures: 2 tests wrong (regex braces, schtasks echo), 1 code wrong in 04's os_jobs._line (always single-quote cron paths; needs a fix ticket).
05 — repair: cron line always single-quotes cwd, STEPPER_HOME, PYTHONPATH and the log path ('\'' for a quote); the three remaining story-1 failures are TEST WRONG, for the tester
06 — agent_api.delete_run/delete_screenshot/delete_flow answer {deleted, error, code}; `stepper delete run|screenshot|flow [--yes]`; list_flows rows carry `own`; a symlinked reports folder is refused
07 — UI delete routes behind confirm.html (POST same path, confirm=yes), refusals mapped to 400/403/404/409, multi-delete 409 result page; btn--danger appended to app.css
08 — Schedules page: eight routes in create_app (id fullmatch + lookup before any call, refusals 400), until filter, schedules.html and schedule_form.html, sidebar link with i-schedules; delete reuses confirm.html
09 — docs/schedules.md written; docs/ui.md has Schedules and Deleting sections with routes and refusals; CLAUDE.md lists stepper/schedules/, schedule and delete commands
10 — bar run end to end: cron line, plist and launchctl argv, run-now, GET /schedules, confirmed report delete all met; unit 3033 passed, pyrepnix 0 new
11 — feature review round 1: schtasks uninstall idempotent, cron under the store lock, stepper_root honoured, pause rollback, build_session_set frees the run lock, UI refuses before confirming (dry_run on delete_*), doc lines fixed
