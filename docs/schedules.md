# Schedules

A schedule runs one or more flows on its own, at set times, with Stepper
closed. Stepper does not keep a timer running. It hands the job to your
computer's own scheduler, which starts `python -m stepper schedule fire <id>`
in your project folder. Each run lands in `reports/` like any other run and
shows on the Reports page.

You manage schedules from the Schedules page of `stepper ui` (see
[ui.md](ui.md)) or from the command line, as below. Both do the same thing.
Schedules need a project folder (`stepper init <folder>`).

## Make one

```bash
stepper schedule add --flow db_smoke --daily 09:00
stepper schedule add --flow db_smoke --flow http_smoke --weekly mon,fri --at 07:30
stepper schedule add --flow db_smoke --every 6 --at 02:00 --label "Night check"
```

Exactly one of `--daily`, `--weekly` or `--every` sets the kind.

| Kind | Flags | Runs |
|---|---|---|
| daily | `--daily HH:MM` | every day at that time |
| weekly | `--weekly mon,tue,wed,thu,fri,sat,sun` and `--at HH:MM` | on those days, at that time; list the days in week order (mon first), each once, or Stepper refuses the schedule |
| every | `--every N`, optional `--at HH:MM` (default `00:00`) | every N hours, counted from `--at` |

- `--at` is required with `--weekly`, optional with `--every`, and refused
  with `--daily`.
- N is one of 1, 2, 3, 4, 6, 8 or 12: the divisors of 24, so the runs fall at
  the same hours every day.
- `--flow` is repeated to run several flows in order, up to 20. A flow that
  does not exist is refused.
- `--label TEXT` is an optional name of up to 60 characters.

Adding a schedule writes it to `schedules.json` and installs its OS job. If
the job cannot be installed, nothing is kept.

## Look, pause, run, remove

```bash
stepper schedule list                # id, when, flows, next run, last result
stepper schedule list --json
stepper schedule pause <id>          # remove the OS job, keep the schedule
stepper schedule resume <id>         # install the OS job again
stepper schedule run-now <id>        # run its flows now, in the foreground
stepper schedule remove <id>         # remove the OS job and the schedule
```

`run-now` prints each run's id and status, records the last result, and exits
1 unless every run passed. It works on a paused schedule. `schedule fire <id>`
is what the OS job runs; it is not for typing: a paused schedule does nothing.

A flow a schedule uses cannot be deleted (`stepper delete flow` refuses it)
until the schedule drops it or is removed.

## How a scheduled flow runs

Each flow runs with its run settings (docs/ui.md#run-settings): the Global
defaults, then the flow's own, from `run_settings.json` in the project, read
when the schedule fires. The browser is always hidden, whatever the settings
say: nobody is watching. If `run_settings.json` cannot be read, each flow fails
with that reason in the last result.

## Where things live

All in your project folder:

| Path | What |
|---|---|
| `schedules.json` | the schedules; written only by Stepper, under `schedules.lock` |
| `schedules/<id>.log` | what the OS job's runs printed, appended (on Windows the job's `.cmd` appends to it too, and the `.cmd` and XML sit beside it) |
| `schedules/<id>.last.json` | the last result, read by `list` and the Schedules page |

The OS job, by system:

| System | The job | Where |
|---|---|---|
| macOS | a LaunchAgent, `com.stepper.schedule.<id>` | `~/Library/LaunchAgents/com.stepper.schedule.<id>.plist` |
| Linux | one line in your crontab, ending `# stepper-schedule:<id>` | `crontab -l` |
| Windows | a Task Scheduler task `\Stepper\<id>` | Task Scheduler |

## When the computer is asleep or off

The OS decides, not Stepper.

- **macOS (launchd)** starts the job once when the Mac wakes, coalescing the
  times it missed into one run. Per Apple's launchd documentation; not
  verified on a real Mac for this feature.
- **Windows (Task Scheduler)**: the task sets `StartWhenAvailable`, so a missed
  run may start late, after the computer is back. Windows was tested with a
  fake `schtasks` only, never on a real Windows machine.
- **Linux (cron)** skips a time the computer was off or asleep. The next time
  that matches runs; the missed one does not.

## See and remove a job by hand

If `schedules.json` is gone but the OS job is not, remove the job yourself.
Replace `<id>` with the schedule's 8-character id.

```bash
crontab -l                                        # Linux: find the line ending '# stepper-schedule:<id>'; crontab -e deletes it
launchctl print gui/$(id -u)/com.stepper.schedule.<id>                       # macOS: is it loaded?
launchctl bootout gui/$(id -u)/com.stepper.schedule.<id>                     # macOS: unload, then delete the .plist
schtasks /Query /TN \Stepper\<id>                 # Windows: is it there?
schtasks /Delete /TN \Stepper\<id> /F             # Windows: remove it
```

A job that fires for an id that is no longer in `schedules.json` fails and
prints the exact command for your system to remove it.
