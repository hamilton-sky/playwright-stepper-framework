# Add the schedules.json store and next-run times

Type: task
Status: resolved
Blocked by: 02
Test first: yes
Level: 3
Story: schedules
Builder: backend
Touches: stepper/schedules/__init__.py, stepper/schedules/store.py, stepper/tests/unit/test_schedule_store.py

Schedules live in the project folder as `schedules.json` (the brief). Level 3: `edit` is
the only writer of the user's schedules.json, so a mistake here loses the user's
schedules (data that could be lost). This ticket adds
the new package `stepper/schedules/` (new) and its pure data layer,
`stepper/schedules/store.py` (new): the file's shape, its validation, safe writes and the
next run time. It knows nothing about the OS scheduler (ticket 04) or about whether a
flow name resolves (ticket 05 checks that in agent_api).

- `schedules_path(project=None) -> Path`: `<project>/schedules.json`, the project from
  `stepper.bootstrap.project.require_project()`; `NoProject` propagates, and a source
  checkout with no project is also `NoProject` here (schedules need a project folder).
  `state_dir(project)` is `<project>/schedules/`.
- `validate(entry: dict) -> str | None`: why an entry is wrong, or None. Rules from
  spec.md § Interfaces: `id` `^[0-9a-f]{8}$`; `kind` one of `daily`, `weekly`, `every`;
  `at` `HH:MM` 00:00–23:59 (required for daily and weekly; for every, default `00:00`);
  `days` a non-empty subset of `mon`..`sun` for weekly only, stored in week order without
  duplicates; `every_hours` for every only, one of 1, 2, 3, 4, 6, 8, 12 (spec.md §
Decisions, "Every N hours"; any other value is `every_hours must be one of 1, 2, 3, 4,
6, 8, 12`);
  `flows` 1–20 names matching `agent_api._NAME` (copy the pattern, do not import
  agent_api); `label` optional, at most 60 characters, no control characters; `paused`
  a bool. The message names the field and the value (`25:00 is not a time; use HH:MM,
  00:00-23:59`).
- `load(project) -> list[dict]`: the entries; `[]` when the file does not exist. An
  unreadable file, one that is not `{"version": 1, "schedules": [...]}`, or an invalid
  entry raises `ScheduleFileError` naming the file and the problem: nothing is ever
  dropped or rewritten silently.
- `edit(project, change)`: the only writer. Under `run_lock.hold_waiting(<project>/
  schedules.lock, 10)` (ticket 02) it loads, calls `change(entries)` which returns the new
  list, validates every entry, writes to a temp file in the same folder and
  `os.replace`s it. A `ScheduleFileError` on load means nothing is written.
- `new_id(existing) -> str`: `secrets.token_hex(4)`, retried on a clash.
- `next_run(entry, now) -> datetime | None`: naive local time strictly after `now`;
  `None` when `paused`. Daily: the next `at`. Weekly: the next listed weekday at `at`.
  Every: the next of the daily times `at + k*N` (k = 0 .. 24/N - 1, mod 24 hours).
- `describe(entry) -> str`: "Daily at 09:00", "Mon, Wed at 07:30", "Every 6 hours from
  00:15" — what the CLI list and the Schedules page print.
- `read_last(project, id) -> dict | None` and `write_last(project, id, result)` for
  `schedules/<id>.last.json` (written atomically; an unreadable file reads as None).

## Not in this ticket

- Installing anything in the OS: ticket 04.
- Checking that a flow name resolves, `fire`, the CLI and agent_api: ticket 05.

## Done when

- `python3 -m pytest stepper/tests/unit/test_schedule_store.py -q` passes, covering:
  each validation rule with its message; `load` of a missing file is `[]` and of a
  malformed one raises without changing the file; `edit` round-trips and two threads
  each adding an entry through `edit` leave both; `next_run` for daily (before and after
  the time today), weekly across a week end, every-N across midnight, and paused; and
  `describe` for each kind.
- All existing tests still pass.

```check
$ python3 -m pytest stepper/tests/unit/test_schedule_store.py -q
prints passed
```

## Reference

- spec.md § Interfaces (the schedule shape), § Design (files under the project), § Edge cases
- spec.md § Decisions, "Every N hours" (the allowed `every_hours` values)
- stepper/bootstrap/project.py (`require_project`, `NoProject`)

## Answer

**Built**: `stepper/schedules/__init__.py`, `stepper/schedules/store.py` (schedules_path, state_dir, validate, load, edit, new_id, next_run, describe, read_last, write_last, ScheduleFileError), `stepper/tests/unit/test_schedule_store.py` (58 tests; failing-test commit 43e228e came first).

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_schedule_store.py -q` printed `58 passed`. It covers each validation rule with its message, missing and malformed `load` (file bytes unchanged), `edit` round trip, invalid result and failing change leave the file alone, 8 threads each adding an entry keep all 8, lock timeout reported, next_run (daily, weekly across the week end, every-N across midnight, paused), describe for each kind, last-result round trip.
- Acceptance `test_interfaces.py -k next_run` printed `4 passed`; `test_packaging.py test_layer_contract.py test_run_lock.py` printed `160 passed`; `compileall` exit 0.
- All existing tests still pass: left to the conductor's gate.

**Decisions**:
- `schedules_path(None)` raises `NoProject` also for a source checkout with no project (`require_project()` returns None there; the store converts it), as the ticket says.
- `validate` rejects `days` that are duplicated or out of week order (the ticket says "stored in week order"), and `days`/`every_hours` on the wrong kind. Ticket 05's add must sort `days` before saving. Unknown extra keys (for example `job`) are allowed and kept.
- `ScheduleFileError` subclasses ValueError. A lock timeout also raises it (message names the lock file).
- `edit` also rejects duplicate ids and a `change` that returns a non-list. `write_last`/`read_last` take a validated id only (ValueError / None for a bad id) so an id cannot escape `schedules/`.
- Temp files are `<name>.<pid>.<random>.tmp` (random added because threads share a pid) and are removed on failure.

**Shortcuts taken**: none. Limit: `next_run` looks 8 days ahead and ignores DST (naive local time, as the spec says).

**For later tickets**: `edit(project, change)` returns the written list. `load`/`edit` take a project path or None (None means `require_project()`). Ticket 05 must keep `days` in week order and put `at` on every kind except `every`. The read-only `list_schedules` can call `load` without the lock.

