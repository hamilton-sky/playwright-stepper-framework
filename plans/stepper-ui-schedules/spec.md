# Stepper UI schedules and deletes — Spec

## Problem

Today a flow runs only when someone starts it: `stepper run`, Run on the UI's Flows
page, or an MCP client. A daily check therefore needs a person every day, and the UI
must be open for it. The UI's own docs promise schedules as the next feature
(`docs/ui.md`, "Not here yet").

Every run also leaves a folder under the project's `reports/` (summary, steps,
screenshots, `logs/run.log`, `videos/`), and a saved flow stays in the project's
`sites/<site>/workflows/` or `domains/<domain>/workflows/` for good. Nothing in the UI,
the CLI or the agent API removes either, so old reports, screenshots and abandoned
flows pile up and the only way out is the file manager.

## Goal and the bar

Flows run on their own at set times (daily, weekly on chosen days, every N hours),
started by the computer's own scheduler (launchd on macOS, the user's crontab on Linux,
Task Scheduler on Windows), so they run with the UI closed. Schedules are made and
managed from a Schedules page in the UI or from `stepper schedule ...`, and a scheduled
run lands in Reports like any other. The UI, the CLI and the agent API can delete a run
report, one screenshot of a run, a flow the user saved, and a schedule, with a
confirmation, and never anything outside the project's reports and flows.

`stepper` below is the console script; `python3 -m stepper` is the same entry point and
is what tests call (a checkout need not be pip-installed).

**The bar** (all of it, run by ticket 10):

1. With `HOME` and `STEPPER_HOME` set to temp folders and a fake `crontab` first on
   `PATH`, `python3 -m stepper schedule add --flow db_smoke --daily 09:00` exits 0,
   `<STEPPER_HOME>/schedules.json` holds one schedule for `db_smoke` at `09:00`, and
   the fake crontab received a table holding a line that starts `0 9 * * *` and runs
   `schedule fire <id>`. The same with `platform.system()` patched to `Darwin` (and a
   fake `launchctl` on `PATH`) writes
   `~/Library/LaunchAgents/com.stepper.schedule.<id>.plist` under the temp `HOME`. No
   test reaches the real crontab, launchctl or schtasks.
2. `python3 -m stepper schedule run-now <id>` exits 0 and a new
   `reports/<date>_<time>_db_smoke_NNN/` folder appears, listed by `stepper runs`.
3. `GET /schedules` on the UI lists that schedule with its next run time.
4. `POST /reports/delete` with the run id and `confirm=yes` redirects to `/reports`,
   the run folder is gone, and `GET /reports` no longer lists it.
5. `python3 -m pytest stepper/tests/unit/ -q` (the Test command) and
   `python3 -m pytest plans/stepper-ui-schedules/acceptance -q` pass, and
   `pyrepnix check` prints `0 new`.

## Stories

### Story 1: Schedule flows from the CLI

**As a** Stepper user, **I want** to schedule flows from the terminal, **so that** they
run every day or week without me.

- [ ] `stepper schedule add --flow db_smoke --daily 09:00` prints the new schedule's id,
      its next run time and the OS job it installed, and exits 0.
- [ ] `--flow` may be given several times; the flows run one after another, in that
      order, each as its own `stepper run`, each writing its own report.
- [ ] `--weekly mon,wed,fri --at 07:30` and `--every N [--at HH:MM]` are the other two
      kinds. Exactly one of `--daily`, `--weekly`, `--every` is required; `--at` is
      required with `--weekly`, optional with `--every` (default `00:00`), refused with
      `--daily`.
- [ ] A flow name that does not resolve (`no workflow named 'x'`), a bad time (`25:00`),
      an unknown weekday, or an `--every` value other than 1, 2, 3, 4, 6, 8 or 12
      (`error: --every must be one of 1, 2, 3, 4, 6, 8, 12`) is refused with exit 1, an
      `error:` line, and nothing written: no schedules.json change, no OS job.
- [ ] `stepper schedule list` prints one line per schedule: id, kind and time, flows,
      `paused` when paused, the next run time, and the last result (status and run ids).
      `--json` prints the `list_schedules` answer.
- [ ] `stepper schedule pause <id>` removes the OS job and marks the schedule paused;
      `resume <id>` installs it again; `remove <id>` removes the OS job and the entry.
      An unknown id exits 1 with `error: no schedule '<id>'`.
- [ ] `stepper schedule run-now <id>` runs the schedule's flows now, in the foreground,
      prints each flow's run id and status, records the result as the schedule's last
      result, and exits 0 when every run passed, 1 otherwise. It works on a paused
      schedule.
- [ ] The OS job runs `<python> -m stepper schedule fire <id>` with `STEPPER_HOME` set to
      the project, in the project folder, and appends its stdout and stderr to
      `<project>/schedules/<id>.log` (the crontab line ends `>> '<log>' 2>&1`; the plist
      sets `StandardOutPath` and `StandardErrorPath` to it). `fire` does what `run-now`
      does, but for a paused schedule runs nothing, prints
      `schedule <id> is paused; nothing ran` on stdout and exits 0; for an id that is not
      in schedules.json it prints `error: no schedule '<id>'; remove its OS job with ...`
      on stderr and exits 1. `fire` itself writes no file but the last result.
- [ ] Every command here needs a project folder (`STEPPER_HOME` or a `stepper.toml`), as
      `run` does.

### Story 2: Delete reports, screenshots and flows from the CLI and agent API

**As a** Stepper user or an agent, **I want** to delete old run reports, single
screenshots and flows I saved, **so that** my project holds only what I still need.

- [ ] `stepper delete run <run_id> [<run_id> ...] --yes` removes each run's whole folder
      (summary, steps, screenshots, log, videos) and prints one line per id.
- [ ] `stepper delete screenshot <run_id> <name>.png --yes` removes that one file; the
      run's report stays and no longer lists it.
- [ ] `stepper delete flow <name> --yes` removes the flow file from the project folder.
- [ ] Without `--yes` at a terminal the command asks `Delete ...? [y/N]` and does nothing
      unless the answer is `y` or `yes`; without `--yes` and no terminal it exits 1 and
      deletes nothing.
- [ ] A run whose process is still running is refused: `error: run '<id>' is still
      running`. The same for a screenshot of a running run.
- [ ] A flow that ships with Stepper (anything outside the project folder) is refused:
      `error: '<name>' ships with Stepper; only flows in your project folder can be
      deleted`.
- [ ] A flow named by a schedule is refused, naming every such schedule:
      `error: '<name>' is used by schedule <id> (<label>); remove it from the schedule
      first`.
- [ ] A run id that is not a run folder name, a screenshot name with a `/`, `\` or `..`,
      or not ending `.png`, a run folder or screenshot that is a symlink, or a path that
      resolves outside the project's `reports/` is refused, and nothing is deleted.
- [ ] The agent API answers `{"deleted": True, ...}` or `{"deleted": False, "error":
      ...}` and never raises for any of these refusals.
- [ ] Each refused item in a multi-id `delete run` is reported; the others are still
      deleted; the exit code is 1 if any was refused.

### Story 3: Delete from the UI with a confirmation

**As a** Stepper user in the UI, **I want** to delete reports, screenshots and my flows
from the page I am looking at, **so that** I can clean up without leaving the UI.

- [ ] The Reports page has a checkbox on each run and a "Delete selected" button. Each
      run row and the run report page have a Delete button. Each screenshot on the run
      report page has a Delete button. Each flow on the Flows page that lives in the
      project folder has a Delete button; a shipped flow has none.
- [ ] Every delete first shows a confirmation page in the UI's own layout naming what
      will be deleted (run ids, screenshot name, flow name), with **Delete** and
      **Cancel**. Nothing is deleted until Delete on that page is pressed.
- [ ] After a confirmed delete the browser lands on the page the item was listed on
      (Reports, the run report, Flows), and the item is gone from it.
- [ ] A refusal (running run, shipped flow, flow used by a schedule, bad id) shows the
      reason on the error page (status 409 for "running" or "in use", 403 for a shipped
      flow, 400 for a malformed request, 404 for an unknown item) and deletes nothing.
- [ ] Every delete route is a POST behind the UI's existing gate: no cookie is 403, a
      foreign or missing Origin is 403, a foreign Host is 400.

### Story 4: Manage schedules on the Schedules page

**As a** Stepper user in the UI, **I want** a Schedules page, **so that** I can set up and
watch scheduled runs without the terminal.

- [ ] The sidebar has a Schedules link between Reports and Live, with its own icon,
      shown like the others (dark theme, label hidden when the sidebar is collapsed).
- [ ] `/schedules` lists each schedule: label, kind and time in words ("Daily at 09:00",
      "Mon, Wed at 07:30", "Every 6 hours from 00:15"), its flows, Paused when paused,
      the next run time (absolute, plus a relative "in 5 min", "in 9 h", "in 2 days" — a future-time
      filter `until`, since `ago` only describes the past; "Paused" instead
      when paused), and the last result as a status badge linking to that run's report
      (`/runs/<run_id>`), or "Not run yet".
- [ ] "New schedule" opens a form: label (optional), flows (checkbox list of every flow
      name), kind (daily, weekly, every N hours), time, weekdays (weekly), N (every).
      Saving with valid values installs the OS job and returns to `/schedules` showing
      it. Invalid values re-show the form with the error and keep what was entered
      (status 400).
- [ ] Edit opens the same form filled in; saving replaces the schedule and its OS job.
- [ ] Pause and Resume are one button each; Delete asks for confirmation as in Story 3.
- [ ] With no schedules the page says what schedules are and offers "New schedule".
- [ ] Without a project folder the page shows the same "no project" message the other
      pages show.

## Scope

In:
- `stepper/schedules/` (new): the schedules.json store, next-run times, the three OS job
  backends, and `fire`.
- A run lock: a run's folder is locked while its process lives, so deletes can refuse it.
- `agent_api`: `list_schedules`, `add_schedule`, `update_schedule`, `remove_schedule`,
  `pause_schedule`, `resume_schedule`, `run_schedule`, `delete_run`,
  `delete_screenshot`, `delete_flow`; `list_flows` rows gain `own`.
- CLI: `stepper schedule list|add|remove|pause|resume|run-now|fire` and
  `stepper delete run|screenshot|flow`.
- UI: the Schedules page and its POST routes; delete buttons, multi-select on Reports,
  the confirmation page.
- Docs: `docs/ui.md`, a new `docs/schedules.md`, `CLAUDE.md`'s directory tree and run
  commands.

Not in scope:
- Notifications (email, Slack, desktop): out per the brief.
- Cron-syntax input: out per the brief; only the three kinds.
- Running on another machine or through Jobatarium: out; `stepper mcp --job` is
  unchanged.
- Retrying a failed scheduled run: out; the next fire is the next try.
- Trash or undo: out; deletes are permanent (the confirmation page says so).
- MCP tools for schedules and deletes: a later round, by the user's decision (Decided,
  2026-12-15). The agent API functions exist; `stepper/mcp_server.py` is unchanged.
- Run now from the UI: the brief lists it for the CLI only; the UI's Run button on the
  Flows page already runs flows now.
- Catching up runs missed while a Linux machine was off: cron does not (Risks).

## Happy path

1. In a project, `stepper schedule add --flow db_smoke --daily 09:00` → schedules.json
   gains `{"id": "3f9a2c1d", "kind": "daily", "at": "09:00", "flows": ["db_smoke"], ...}`,
   the user's crontab gains `0 9 * * * cd '<project>' && STEPPER_HOME='<project>' ...
   -m stepper schedule fire 3f9a2c1d >> '<project>/schedules/3f9a2c1d.log' 2>&1 #
   stepper-schedule:3f9a2c1d` → the CLI prints `3f9a2c1d  Daily at 09:00  db_smoke
   next 2026-12-16 09:00  (cron)`.
2. At 09:00 cron starts `fire 3f9a2c1d` → it runs `stepper run db_smoke` (as `run_flow`
   does) → a report folder appears under `reports/` → `schedules/3f9a2c1d.last.json`
   records `{at, status, runs: [{flow, run_id, status}]}`.
3. The user opens the UI → Schedules shows "Daily at 09:00 · db_smoke · next tomorrow
   09:00 · ✓ Passed" with the badge linking to `/runs/<run_id>`. Reports lists the run.
4. On Reports the user ticks three old runs → Delete selected → the confirmation page
   lists the three ids → Delete → back on Reports without them.

## Edge cases

| Trigger | Expected behaviour | Handled in ticket |
|---|---|---|
| The crontab cannot be read (`crontab -l` fails for any reason but "no crontab for") | Nothing is written to it; add/pause/remove fails with the tool's message; schedules.json unchanged | 04 |
| The user's crontab has other lines | Kept byte for byte; only lines ending `# stepper-schedule:<id>` for this id are replaced or removed | 04 |
| OS job install fails after the entry was saved | The entry is removed again; the error is reported; nothing half-made remains | 05 |
| OS job removal fails on `remove` | The entry is kept so the user can retry; the error names the job | 05 |
| `fire` for an id not in schedules.json (an orphaned job) | Exit 1, `error: no schedule '<id>'; remove its OS job with ...` on stderr (which the OS job's redirect appends to the log) | 05 |
| `fire` for a paused schedule | Exit 0, nothing runs, `schedule <id> is paused; nothing ran` on stdout (appended to the log by the job's redirect) | 05 |
| A scheduled flow was deleted or renamed since | That flow's entry in the last result is `{"flow", "status": "failed", "error": "no workflow named ..."}`; later flows still run | 05 |
| Two writers change schedules.json at once (UI and CLI) | Serialised by a lock file; neither loses the other's change | 03 |
| schedules.json is hand-edited and invalid | `list_schedules` answers with an `error` naming the file and the problem; add/remove refuse rather than overwrite it | 03 |
| The project path contains a newline (any OS), or `"` / `%` (Windows) | add refuses with a message naming the character; nothing installed | 04 |
| Delete a run whose `stepper run` is still going (UI, CLI, cron) | Refused, 409 in the UI | 02, 06, 07 |
| Delete a run left incomplete by a crash | Allowed: no live process holds its lock | 02, 06 |
| Run folder or screenshot is a symlink, or the reports folder resolves elsewhere through one | Refused, nothing deleted | 06 |
| Delete a flow that ships with Stepper, or a project flow that is a symlink | Refused (403 in the UI) | 06, 07 |
| Delete a flow a schedule uses | Refused naming each schedule (409 in the UI) | 06, 07 |
| Multi-select delete with one running run among several | The others are deleted; a 409 page lists what was deleted and the refused id with its reason | 07 |
| The Mac is asleep at the scheduled time | launchd runs it once on wake (missed times coalesced) | 04 |
| A Windows PC is off or asleep | The task is registered with StartWhenAvailable, so Task Scheduler may start it after the missed time | 04 |
| A Linux machine is off at the scheduled time | The run is skipped; the next one runs on time; docs say so | 04, 09 |

## Design

```
 UI /schedules ─┐                       ┌─► schedules.json  (project)
 stepper        ├─► agent_api ─► stepper/schedules/store.py
 schedule ...  ─┘   (schedule fns)      │       next_run()
                                        └─► os_jobs.py ─► crontab │ launchd plist │ schtasks
                                                                     │
 OS scheduler at HH:MM ─► python -m stepper schedule fire <id> ◄─────┘
        fire.py ─► agent_api.run_flow(flow) ─► `stepper run` ─► reports/<run>/
              └─► schedules/<id>.last.json  (last result, read by list_schedules)

 UI delete / stepper delete ─► agent_api.delete_run|delete_screenshot|delete_flow
        ├─ run_lock.is_held(reports/<run>/run.lock)? ─► refuse "still running"
        ├─ path checks (pattern, no symlink, inside reports/ or project) ─► refuse
        └─ store: flow used by a schedule? ─► refuse naming it
        else shutil.rmtree / unlink
```

Files the feature adds under the project folder:

```
<project>/
  schedules.json            the definitions (written by add/update/remove/pause/resume)
  schedules/<id>.last.json  the last result (written only by fire / run-now)
  schedules/<id>.log        the OS job's stdout and stderr
  schedules/<id>.xml        Windows only: the task definition given to schtasks /XML
  schedules/<id>.cmd        Windows only: the wrapper that sets STEPPER_HOME
  schedules.lock            held while schedules.json is read-modify-written
reports/<run>/run.lock      held by a live run's process
```

The OS job files: macOS `~/Library/LaunchAgents/com.stepper.schedule.<id>.plist`;
Linux the user's crontab (one line per schedule, marked `# stepper-schedule:<id>`);
Windows a task `\Stepper\<id>`.

### Decisions

- **Where schedules logic lives** — options: A. a new package `stepper/schedules/`
  (`store.py`, `os_jobs.py`, `fire.py`) with thin `agent_api` wrappers; B. everything in
  `agent_api.py`. Chosen: A. Why: `agent_api.py` is already 971 lines, the OS backends are
  per-platform code best tested on their own, and `stepper/ui/launcher.py` sets the
  precedent of OS-specific code in its own module.
- **Pause** — options: A. remove the OS job and keep the entry with `paused: true`;
  B. disable the job in place (`launchctl disable`, comment the cron line,
  `schtasks /Change /DISABLE`). Chosen: A. Why: one code path per backend (install,
  uninstall) instead of three more, and the scout could not verify B's Windows command.
- **The last result** — options: A. `fire` writes `schedules/<id>.last.json`;
  B. `fire` writes into schedules.json. Chosen: A. Why: the OS job and the UI would
  otherwise both write schedules.json, and a long run holding its lock would block every
  edit; with A each file has one writer.
- **How a delete knows a run is running** — options: A. the run's process holds an OS
  file lock on `reports/<run>/run.lock` (`fcntl.flock` on POSIX, `msvcrt.locking` on
  Windows) from the moment the folder is made until the sessions are closed, and a
  delete tries the lock without waiting; B. treat a run as running when it has no
  `summary.json` and a file in it changed in the last N minutes. Chosen: A. Why: exact
  for runs from the UI, the CLI and the OS scheduler alike, freed by the OS when a run
  crashes, and standard library only; B deletes a run silent for longer than N minutes
  (a long wait step) and blocks deleting a crashed one for N minutes.
- **Confirmation** — options: A. the delete POST without `confirm=yes` answers a
  confirmation page in the UI layout, whose Delete button posts again with
  `confirm=yes`; B. a `<dialog>` opened by a script on the page. Chosen: A. Why: the CSP
  allows only same-origin scripts, A works with no script at all, and a test can drive it
  over HTTP. Rejected B would add a script and still need A's server check.
- **macOS install command** — options: A. `launchctl bootstrap gui/<uid> <plist>` and
  `launchctl bootout gui/<uid>/<label>`; B. legacy `launchctl load -w` / `unload -w`.
  Chosen: A. Why: the launchctl man page lists load and unload under "LEGACY
  SUBCOMMANDS" with bootstrap and bootout as the recommended alternatives (map.md
  sources).
- **Windows install** — options: A. write a task XML (with `StartWhenAvailable`) plus a
  `.cmd` wrapper, `schtasks /Create /XML <file> /TN \Stepper\<id> /F`; B. `schtasks
  /Create /SC ... /TR "<command>"`. Chosen: A. Why: `/TR` is limited to 262 characters
  and has no way to set `STEPPER_HOME`, and only the XML can set StartWhenAvailable so
  a missed run is caught up like on macOS (map.md sources).
- **Linux** — crontab, not systemd timers: the brief's assumption, kept. Consequence:
  a run missed while the machine is off is skipped (documented, Risks).
- **Every N hours** — decided by the user in the brief (recorded in ticket 01, already
  resolved): N is one of 1, 2, 3, 4, 6, 8, 12, the divisors of 24. The runs are the
  daily times `at + k*N` (k = 0 .. 24/N - 1, mod 24 hours; `at` defaults to `00:00`),
  so `--every 6 --at 00:15` runs at 00:15, 06:15, 12:15, 18:15 every day. Every backend
  writes those times exactly: a cron hour list, a launchd array of {Hour, Minute}, a
  schtasks daily trigger with `Repetition` `Interval` `PT<N>H` over `Duration`
  `PT<24-N>H`. Rejected: any N from 1 to 23 through an hourly job and a due check in
  `fire` (cron's `*/N` leaves a gap at midnight; map.md sources).
- **MCP** — decided by the user (Decided, 2026-12-15): schedule and delete MCP tools
  come in a later round, not this plan. `stepper/mcp_server.py` is unchanged; the
  agent_api functions are what that round will wrap. (A tool that installs OS jobs is
  persistent code execution on the user's machine and a delete tool destroys reports,
  so that round needs its own consent design.)
- **CLI delete shape** — options: A. one new command `stepper delete run|screenshot|flow`
  with `--yes`; B. flags on existing commands (`runs <id> --delete`). Chosen: A. Why:
  there is no `flows` command to hang a flow delete on, and one command keeps the three
  alike; `--yes` follows `heal apply --yes`.
- **Story depths** — `schedules` (03–05) is `strict`: it is the only writer of the
  user's schedules.json (03, level 3, data that could be lost), rewrites the user's
  crontab and installs OS jobs that run code unattended. `pages` (07–09) is `strict`: new POST routes
  that delete files, reachable by any page in the user's browser.

## Interfaces

All agent_api functions take a keyword-only `stepper_root: Path | None = None` like the
existing ones (tests pass a temp one), never raise for a refusal, and answer with an
`error` key on a refusal.

Schedule (as returned by `list_schedules` and the add/update answers):

```json
{"id": "3f9a2c1d", "label": "Morning checks", "kind": "daily|weekly|every",
 "at": "09:00", "days": ["mon", "wed"], "every_hours": 6,
 "flows": ["db_smoke"], "paused": false,
 "next_run": "2026-12-16T09:00:00",          // local time; null when paused
 "last": {"at": "2026-12-15T09:00:04", "status": "passed|failed",
          "runs": [{"flow": "db_smoke", "run_id": "...", "status": "passed",
                    "error": "only when it did not run"}]} | null,
 "job": {"backend": "cron|launchd|schtasks", "path": "<plist or xml path, or 'crontab'>"}}
```

`days` only for `weekly`, `every_hours` only for `every` (one of 1, 2, 3, 4, 6, 8, 12). `id` matches `^[0-9a-f]{8}$`.
`label` is optional free text up to 60 characters (no newline). `flows` are 1 to 20 flow
names matching `agent_api._NAME`, each resolving by name when saved.

- `agent_api.list_schedules() -> {"schedules": [...], "path": "<project>/schedules.json"}`
  or `{"schedules": [], "error": ...}`.
- `agent_api.add_schedule(flows, kind, *, at=None, days=None, every_hours=None,
  label=None) -> {"added": True, "schedule": {...}}` or `{"added": False, "error": ...}`.
- `agent_api.update_schedule(schedule_id, flows, kind, *, at=None, days=None,
  every_hours=None, label=None) -> {"updated": True, "schedule": {...}}` or error. Keeps
  `paused`.
- `agent_api.remove_schedule(schedule_id) -> {"removed": True, "id"}` or error.
- `agent_api.pause_schedule(schedule_id)` / `resume_schedule(schedule_id) ->
  {"paused": bool, "schedule": {...}}` or error.
- `agent_api.run_schedule(schedule_id) -> {"ran": True, "status": "passed|failed",
  "runs": [...]}`: what run-now and fire do; records the last result.
- `stepper.schedules.store.next_run(schedule: dict, now: datetime) -> datetime | None`
  (naive local time, strictly after `now`; None when paused).
- `agent_api.delete_run(run_id) -> {"deleted": True, "run_id"}` or
  `{"deleted": False, "error", "code": "running|invalid|not_found"}`.
- `agent_api.delete_screenshot(run_id, name) -> {"deleted": True, "run_id", "name"}` or
  the same error shape.
- `agent_api.delete_flow(name) -> {"deleted": True, "name", "path"}` or
  `{"deleted": False, "error", "code": "shipped|in_use|invalid|not_found",
  "schedules": [ids]}` (`schedules` with `in_use`).
- `agent_api.list_flows(...)` rows gain `"own": bool` — true for a flow whose file is in
  the project folder.
- `stepper.engine.reporter.run_lock`: `hold(path) -> handle` (non-blocking; raises
  `OSError` when held), `release(handle)`, `is_held(path) -> bool`.

CLI (`python3 -m stepper ...`; exit 0 on success, 1 on a refusal or a failed run, 2 on
a usage error):

```
schedule list [--json]
schedule add --flow NAME [--flow NAME ...] (--daily HH:MM | --weekly DAYS --at HH:MM
             | --every N [--at HH:MM]) [--label TEXT]       DAYS: mon,tue,...,sun
schedule remove ID | pause ID | resume ID | run-now ID | fire ID
delete run RUN_ID [RUN_ID ...] [--yes]
delete screenshot RUN_ID NAME [--yes]
delete flow NAME [--yes]
```

UI routes (all behind `LocalOnly`; POSTs take a urlencoded form; success is a 303):

| Method | Path | Does |
|---|---|---|
| GET | `/schedules` | the Schedules page |
| GET | `/schedules/new` | the empty form |
| POST | `/schedules` | add; 303 to `/schedules`, or the form again with 400 |
| GET | `/schedules/{id}/edit` | the filled form; 404 for an unknown id |
| POST | `/schedules/{id}` | update; as add |
| POST | `/schedules/{id}/pause`, `/schedules/{id}/resume` | 303 to `/schedules` |
| POST | `/schedules/{id}/delete` | confirm page, then remove with `confirm=yes` |
| POST | `/reports/delete` | fields `run` (1–200 ids), `confirm`; 303 to `/reports` when every id was deleted, else a 409 page listing what was deleted and each refused id with its reason |
| POST | `/runs/{run_id}/delete` | confirm, then delete; 303 to `/reports` |
| POST | `/runs/{run_id}/screenshots/{name}/delete` | confirm, then delete; 303 to `/runs/{run_id}` |
| POST | `/flows/{name}/delete` | confirm, then delete; 303 to `/flows` |

Form fields for add/update: `label`, `flow` (repeated), `kind`, `at`, `day` (repeated,
`mon`..`sun`), `every_hours`.

## Migration and compatibility

Additive. A project without schedules.json has no schedules. Runs made before this
feature have no `run.lock` and are never "running". `list_flows` rows gain a key. No
existing route, command or answer changes shape.

## Risks

- The crontab rewrite could lose the user's own cron lines — read first, refuse to write
  when reading failed, change only marked lines, and test with other lines present (04).
- A schedule is code that runs unattended — only flow names that resolve are accepted,
  the job runs the package's own CLI, and every value placed in a crontab line, plist,
  XML or `.cmd` is validated or quoted for that format (04, level 3).
- schtasks `/XML` file encoding and the exact behaviour of StartWhenAvailable are
  unverified on a real Windows host; the builder writes the XML as UTF-16 with a BOM and
  docs say Windows is tested with a fake schtasks only.
- Linux cron skips runs missed while the machine is off — docs say so.
- A delete route is reachable by a page in the user's browser — it is a POST behind the
  cookie, Host and Origin checks, needs `confirm=yes`, and validates every id and name.

## UI

### Sidebar — Schedules added

```
┌──────────────────────┐
│ ◇ Stepper            │
│  ▣ Flows             │
│  ▤ Reports           │
│  ◷ Schedules         │
│  ◉ Live          2   │
└──────────────────────┘
```

### Schedules — loaded

```
┌──────────────────────────────────────────────────┐
│ Schedules                      [ New schedule ]  │
│ Flows that run on their own, started by this     │
│ computer's scheduler, even with Stepper closed   │
├──────────────────────────────────────────────────┤
│ Morning checks                                   │
│ Daily at 09:00 · db_smoke, http_smoke            │
│ Next: 2026-12-16 09:00 · tomorrow                │
│ Last: [✓ Passed] 2026-12-15 09:00                │
│            [ Edit ] [ Pause ] [ Delete ]         │
├──────────────────────────────────────────────────┤
│ 7d01be42                                Paused   │
│ Every 6 hours from 00:15 · sd_smoke_test         │
│ Next: Paused                                     │
│ Last: Not run yet                                │
│            [ Edit ] [ Resume ] [ Delete ]        │
└──────────────────────────────────────────────────┘
```

### Schedules — empty

```
┌──────────────────────────────────────────────────┐
│ Schedules                                        │
├──────────────────────────────────────────────────┤
│              No schedules yet                    │
│ A schedule runs flows at set times through this  │
│ computer's own scheduler. Reports land in        │
│ Reports like any run.                            │
│              [ New schedule ]                    │
└──────────────────────────────────────────────────┘
```

### New schedule — form, with an error

```
┌──────────────────────────────────────────────────┐
│ New schedule                                     │
│ ! 25:00 is not a time; use HH:MM, 00:00-23:59    │
│ Label   [Morning checks________]                 │
│ Flows   ✓ db_smoke   ☐ http_smoke  ☐ sd_smoke... │
│ Runs    (•) Daily ( ) Weekly ( ) Every N hours   │
│ At      [25:00]                                  │
│ Days    ☐Mon ☐Tue ☐Wed ☐Thu ☐Fri ☐Sat ☐Sun        │
│ Every   [ 6 ▼] hours                             │
│           [ Save schedule ]  [ Cancel ]          │
└──────────────────────────────────────────────────┘
```

### Reports — selection

```
┌──────────────────────────────────────────────────┐
│ Reports                      [ Delete selected ] │
├──────────────────────────────────────────────────┤
│ ✓ [✓ Passed] db_smoke  12 min ago  [Open][Delete]│
│ ✓ [✕ Failed] sd_happy  yesterday   [Open][Delete]│
│ ☐ [✓ Passed] db_smoke  2 days ago  [Open][Delete]│
└──────────────────────────────────────────────────┘
```

### Confirm delete

```
┌──────────────────────────────────────────────────┐
│ Delete 2 run reports?                            │
│ This removes each folder with its screenshots,   │
│ log and video. It cannot be undone.              │
│  · 2026-12-15_09-00-04_db_smoke_001              │
│  · 2026-12-14_16-00-00_sd_happy_path_001         │
│              [ Delete ]  [ Cancel ]              │
└──────────────────────────────────────────────────┘
```
