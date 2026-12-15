# Install and remove a schedule's OS job: launchd, crontab, Task Scheduler

Type: task
Status: open
Blocked by: 03
Test first: yes
Level: 3
Story: schedules
Builder: backend
Reviewer: security
Touches: stepper/schedules/os_jobs.py, stepper/tests/unit/test_schedule_os_jobs.py

A schedule must run with the UI closed, so the computer's own scheduler starts it
(the brief). This ticket adds `stepper/schedules/os_jobs.py` (new): one backend per OS,
each able to install and remove the job for one schedule entry from ticket 03's store.
It is level 3: it rewrites the user's crontab, writes into `~/Library/LaunchAgents`, and
installs something that runs code unattended.

The command every backend runs (`job_command(project, schedule_id)`): argv
`[sys.executable, "-m", "stepper", "schedule", "fire", <id>]`, working directory the
project, environment `STEPPER_HOME=<project>` plus `PYTHONPATH=<checkout root>` when
`stepper.bootstrap.project.is_source_checkout()` (the same reason `agent_api._run_command`
sets it), stdout and stderr appended to `<project>/schedules/<id>.log`.

- `backend_for(system=None)`: `platform.system()`, looked up through the `platform`
  module at call time so a test (and the acceptance ticket) can patch it → `Darwin` launchd, `Linux` cron,
  `Windows` schtasks; anything else raises `UnsupportedOS` naming it. Each backend has
  `install(entry, project) -> {"backend", "path"}` and `uninstall(schedule_id, project)`,
  and raises `JobError(message)` on any failure.
- Tools are found with `shutil.which("crontab" | "launchctl" | "schtasks")` at call
  time and run with an argv list, no shell, a timeout, and `# nosec` comments naming
  why (as `stepper/ui/launcher.py` does). A missing tool is a `JobError` naming it. This
  is how tests substitute a fake: a script first on `PATH`.
- **cron**: read the table with `crontab -l`. A non-zero exit whose stderr contains
  `no crontab for` is an empty table; any other failure is a `JobError` and nothing is
  written. Drop every line ending `# stepper-schedule:<id>` for this id, append the new
  line, and install the whole table with `crontab` reading stdin (no file operand).
  Every other line, comment and blank line is kept byte for byte. The line: minute and
  hour fields from the entry (weekly adds day-of-week numbers 0–6; every is an hour list of the
  daily times, `15 0,6,12,18 * * *` for `--every 6 --at 00:15`), then `cd <q(project)> && STEPPER_HOME=<q> [PYTHONPATH=<q>] <q(python)> -m
  stepper schedule fire <id> >> <q(log)> 2>&1 # stepper-schedule:<id>`, where `q` is
  `shlex.quote` and every `%` is then escaped `\%` (crontab(5)). `path` is `"crontab"`.
- **launchd**: write `~/Library/LaunchAgents/com.stepper.schedule.<id>.plist` with
  `plistlib`: `Label`, `ProgramArguments`, `EnvironmentVariables`, `WorkingDirectory`,
  `StandardOutPath`/`StandardErrorPath` (the log), `StartCalendarInterval` (a dict, or an
  array of dicts for weekly days and every-N times; Weekday 0 is Sunday). Then
  `launchctl bootout gui/<uid>/<label>` (its failure ignored: not loaded) and
  `launchctl bootstrap gui/<uid> <plist>`. Uninstall: bootout, then remove the plist.
  `~` is `Path.home()`, so a test's `HOME` decides it.
- **schtasks**: write `<project>/schedules/<id>.cmd` (sets `STEPPER_HOME` and, for a
  checkout, `PYTHONPATH`, `cd /d` to the project, runs the command, appends to the log)
  and `<project>/schedules/<id>.xml`, a task definition built with
  `xml.etree.ElementTree` whose `CalendarTrigger` matches the kind (every: a daily
  trigger at `at` with `Repetition` `Interval` `PT<N>H` and `Duration` `PT<24-N>H`, so
  exactly 24/N runs a day; map.md sources), with
  `StartWhenAvailable` true and an `Exec` of the `.cmd`, written as UTF-16 with a BOM.
  Then `schtasks /Create /XML <xml> /TN \Stepper\<id> /F`. Uninstall: `schtasks /Delete
  /TN \Stepper\<id> /F`, then remove both files.
- Refuse (`JobError`, nothing written) a project path or Python path holding a newline
  or carriage return on any OS, or `"`, `%` or `!` for schtasks (the `.cmd` would expand
  them). The id is re-checked against `^[0-9a-f]{8}$` before it is placed anywhere.

## Not in this ticket

- When to install or remove (add, pause, resume, remove, edit) and rolling back a failed
  install: ticket 05.
- `stepper schedule fire` itself: ticket 05.

## Done when

- `python3 -m pytest stepper/tests/unit/test_schedule_os_jobs.py -q` passes. The tests
  never run a real scheduler: they set `HOME` to a temp folder, put fake `crontab`,
  `launchctl` and `schtasks` scripts first on `PATH` that record their argv and stdin to
  files, and patch `platform.system()`. They show: the cron line for daily, weekly and
  every; a table with other lines and comments keeps them exactly after install and
  after uninstall; a failing `crontab -l` (not "no crontab") writes nothing; a `%` in the
  project path is escaped; the launchd plist parses with `plistlib` and holds the
  expected keys, and bootstrap is called with `gui/<uid>`; the schtasks XML parses and
  has `StartWhenAvailable`, and for `--every 6` a `Repetition` of `PT6H` over `PT18H`; uninstall removes what install made; a newline in the
  project path is refused on every backend.
- All existing tests still pass, and `pyrepnix check` prints `0 new`.

```check
$ python3 -m pytest stepper/tests/unit/test_schedule_os_jobs.py -q
prints passed
$ pyrepnix check
prints 0 new
```

## Reference

- spec.md § Design (job files), § Decisions (macOS, Windows, Linux), § Risks
- map.md § Decisions so far (launchd, launchctl, crontab, schtasks sources)
- spec.md § Decisions, "Every N hours"; stepper/ui/launcher.py (per-OS files, `# nosec` style);
  stepper/agent_api.py `_run_command` (read-only here: the PYTHONPATH rule)

## Answer
