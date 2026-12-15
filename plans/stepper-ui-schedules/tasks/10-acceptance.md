# Run the bar end to end and record the results

Type: task
Status: resolved
Blocked by: 02, 03, 04, 05, 06, 07, 08, 09
Test first: no
Level: 1

The last ticket proves the bar in map.md and spec.md § Goal and the bar. It changes no
code. Run each step below from the top of the repo, write each command and what it
printed under Answer, and resolve the ticket even when a step fails (the conductor runs
the acceptance tests itself once every ticket is resolved).

1. In a scratch shell with `HOME` and `STEPPER_HOME` set to new temp folders (`stepper
   init` the latter) and a fake `crontab` first on `PATH` that saves its stdin to a file:
   `python3 -m stepper schedule add --flow db_smoke --daily 09:00`. Record the exit
   code, `schedules.json`, and the saved table's line (it starts `0 9 * * *` and ends
   `# stepper-schedule:<id>`).
1b. The launchd half of bar item 1. In a second scratch shell with new temp `HOME` and
   `STEPPER_HOME` (`stepper init` the latter) and a fake `launchctl` first on `PATH` that
   records its argv and exits 0, run the same add with `platform.system()` patched to
   `Darwin`:
   `python3 -c "import sys; from unittest import mock; from stepper import cli; from
   stepper.bootstrap import pipeline; mock.patch('platform.system',
   return_value='Darwin').start(); sys.exit(cli.run_cli(pipeline, ['schedule', 'add',
   '--flow', 'db_smoke', '--daily', '09:00']))"`. Record the exit code, that
   `$HOME/Library/LaunchAgents/com.stepper.schedule.<id>.plist` exists, what
   `plistlib.load` reads from it (`StartCalendarInterval` `{Hour: 9, Minute: 0}`,
   `ProgramArguments` ending `schedule fire <id>`, `EnvironmentVariables` holding
   `STEPPER_HOME`), and the recorded `launchctl bootstrap gui/<uid> ...` argv.
2. `python3 -m stepper schedule run-now <id>` and `python3 -m stepper runs`: record the
   new `*_db_smoke_*` run id and status.
3. With the same environment, build the app with `stepper.ui.app.create_app` and a
   Starlette `TestClient` carrying the cookie, as `stepper/tests/unit/test_ui_pages.py`
   does, and record that `GET /schedules` lists the schedule with its next run.
4. With that client, `POST /reports/delete` with the run id (the confirmation page),
   then again with `confirm=yes`; record the 303, that the run folder is gone, and that
   `GET /reports` no longer lists it.
5. The Test command and `pyrepnix check` from commands.md: record the last line of each.

## Not in this ticket

- Fixing anything a step shows broken: a new ticket after this one.

## Done when

- The Answer holds each step's command and output (steps 1, 1b, 2, 3, 4 and 5), and
  says which steps met the bar.
- The unit suite and the security gate pass (below).

```check
$ python3 -m pytest stepper/tests/unit/ -q --deselect "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]"
prints passed
$ pyrepnix check
prints 0 new
$ python3 -m stepper schedule --help
prints run-now
```

## Reference

- map.md § Destination (the bar); spec.md § Goal and the bar, § Happy path

## Answer

**Built**: no code. Recorded the bar below.

**Proof** (scratch HOME and STEPPER_HOME in /tmp, fake `crontab` and `launchctl` first on PATH; the real ones never ran):

1. `python3 -m stepper schedule add --flow db_smoke --daily 09:00` -> exit 0, printed `cb63335b  Daily at 09:00  db_smoke  next 2026-12-16 09:00  (cron)`. schedules.json: `{"version":1,"schedules":[{"id":"cb63335b","kind":"daily","at":"09:00","flows":["db_smoke"],"paused":false}]}`. Saved table line: `0 9 * * * cd '<proj>' && STEPPER_HOME='<proj>' PYTHONPATH='<repo>' /usr/local/bin/python3 -m stepper schedule fire cb63335b >> '<proj>/schedules/cb63335b.log' 2>&1 # stepper-schedule:cb63335b`. MET.
1b. Same add with `platform.system` patched to Darwin, fake launchctl: exit 0, `(launchd)`, `$HOME/Library/LaunchAgents/com.stepper.schedule.5748dac1.plist` exists. plistlib: `StartCalendarInterval {'Hour': 9, 'Minute': 0}`, `ProgramArguments [/usr/local/bin/python3, -m, stepper, schedule, fire, 5748dac1]`, `EnvironmentVariables {PYTHONPATH, STEPPER_HOME=<proj>}`, Label, WorkingDirectory, log paths. launchctl argv recorded: `bootout gui/0/com.stepper.schedule.5748dac1` then `bootstrap gui/0 <home>/Library/LaunchAgents/com.stepper.schedule.5748dac1.plist`. MET.
2. `python3 -m stepper schedule run-now cb63335b` -> exit 0, `db_smoke 2026-12-15_17-12-52_db_smoke_001 passed`; `python3 -m stepper runs` lists `2026-12-15_17-12-52_db_smoke_001  passed  5/6 passed  0.7s`. MET.
3. create_app + TestClient with cookie `stepper_ui`, Origin header: `GET /schedules` -> 200, page holds `cb63335b`, `Daily at 09:00 · db_smoke`, `Next: 2026-12-16 09:00:00 · in 15 h`, `Last: Passed 2026-12-15 17:12:53`. MET.
4. `POST /reports/delete` with `run=<id>` -> 200 confirmation page naming the run, folder still there; again with `confirm=yes` -> 303 to `/reports`; folder gone; `GET /reports` 200 and no longer lists it. MET. (My first try posted a field named `run_id`, which the route rightly refused with 400; the field is `run`.)
5. Test command: `3033 passed, 1 skipped, 1 deselected in 79.76s`. `pyrepnix check`: `Result: healthy - 60 findings (0 new, 60 in baseline, 3 resolved)`. `python3 -m stepper schedule --help` lists run-now. MET.

All steps met the bar.

**Decisions**: none beyond the field name above.

**Shortcuts taken**: none. launchd and cron halves were exercised through fakes only, as planned; no real Mac or Task Scheduler was reached.

**For later tickets**: none. The acceptance tests under plans/stepper-ui-schedules/acceptance are the conductor's to run.
