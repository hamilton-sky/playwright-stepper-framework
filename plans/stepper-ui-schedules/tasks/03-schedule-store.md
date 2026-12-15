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


**Review fixes (round 1)**: failing tests committed first (9 failed), then fixed in store.py; now `67 passed`.
1. `_ID`, `_TIME`, `_FLOW` now use `fullmatch`; tests for a trailing newline on each. The same flaw in `agent_api._NAME` is outside this ticket: a follow-up.
2. `every_hours` must be `type(...) is int`; 6.0 is refused with the "must be one of" message.
3. A label must be `isprintable()`, so U+0085, U+2028 and U+2029 are refused.
4. `edit` checks the project folder exists first and says so, with no 10 s wait.
5. `load` catches `RecursionError` with `ValueError`.
6. Not done: CLAUDE.md is outside Touches. The directory tree needs `stepper/schedules/` when the feature lands (a later ticket or the final one).


## Review findings (round 1, pair review)

QUALITY
Range reviewed: cb9ba7a..c253c3b (END is the ticket's newest commit; HEAD equals END). Answer section not read. Level 3 inputs probed as a hostile caller: id, kind, at, days, every_hours, flows, label, paused, schedule_id for read_last/write_last, the project argument, the change() return value, the lock.
1. major stepper/schedules/store.py:28,29,30: _ID, _TIME and _FLOW are checked with re.match and a `$` anchor, and `$` also matches before a trailing newline. I ran validate on an entry with flows ["a_flow\n"], on id "abcd1234\n" and on at "09:00\n", and each returned None (valid). A newline then reaches schedules.json, the `<id>.last.json` file name, and, in ticket 04, the command line the OS scheduler installs. A newline in a crontab line splits it into a second line, which is a command-injection path. - Use `fullmatch` (or `\Z`) for all three patterns, and add a test for each with a trailing "\n". (rule: no rule; general correctness at an input boundary. The copied agent_api._NAME has the same flaw, so say so in a follow-up.)
2. major stepper/schedules/store.py:100: `hours not in EVERY_HOURS` lets the float 6.0 through, because 6.0 == 6. validate returns None for every_hours 6.0, and next_run then raises TypeError at `range(24 * 60 // step)`. I ran it and got "TypeError: 'float' object cannot be interpreted as an integer". A hand-edited schedules.json would load fine and crash the page and the CLI later. - Require `type(hours) is int`, or reject floats, and test it. (rule: no rule)
3. minor stepper/schedules/store.py:119: `_CONTROL` covers only \x00-\x1f and \x7f. U+0085, U+2028 and U+2029 pass in a label. - Widen the class, or use str.isprintable. (rule: no rule)
4. minor stepper/schedules/store.py:176-187: when the project folder does not exist, hold_waiting fails with OSError for the full 10 s and edit reports "another Stepper process is changing schedules.json", which is wrong and slow. - Check `root.is_dir()` first and name the real cause. (rule: no rule)
5. minor stepper/schedules/store.py:150: a deeply nested file raises RecursionError, which is not caught, so load escapes ScheduleFileError. - Catch RecursionError next to ValueError. (rule: no rule)
6. minor CLAUDE.md: the directory tree does not list stepper/schedules/. - Add it when the feature lands. (rule: CLAUDE.md: the tree documents the layout)

Checked and fine: the pyrepnix gate printed "healthy - 60 findings (0 new, 60 in baseline)". Atomic write plus lock, load never rewriting a bad file, duplicate-id detection, and the next_run logic for daily, weekly, every and paused all read correctly. The 58 tests pass.

STATUS: fail
EVIDENCE: python3 -m pytest stepper/tests/unit/test_schedule_store.py -q printed "58 passed"; a Python probe printed `None None None` for validate on a flow name, id and time each with a trailing newline, and `TypeError: 'float' object cannot be interpreted as an integer` from next_run on every_hours 6.0.
REVIEW: FAIL

SPEC
- `python3 -m pytest stepper/tests/unit/test_schedule_store.py -q` passes, covering the listed cases: MET - I ran it, it printed `58 passed in 0.46s`. The file has 26 test functions, among them a two-threads-through-`edit` test (test_two_threads_adding_entries_keep_both). store.py has the validation rules and messages, `load` ([] for a missing file, ScheduleFileError otherwise, never rewrites), `edit` (lock, load, validate, tmp file plus os.replace), `next_run`, `describe`, `read_last` and `write_last`, as the ticket describes.
- All existing tests still pass: MET (conductor) - the gate ran the whole Test command at c253c3b and it passed.
- scope: OK - the range cb9ba7a..c253c3b (the ticket's last commit) touches stepper/schedules/__init__.py, stepper/schedules/store.py, stepper/tests/unit/test_schedule_store.py, plus plan bookkeeping (map.md, learnings.md, the ticket). Nothing is outside the ticket's Touches. HEAD equals END, so there are no later commits I left out.
- test first: OK - 43e228e added the failing test before c253c3b added the code. The test imports stepper.schedules.store, which did not exist before, so it could not pass without the production change.

Acceptance tests: the conductor's acceptance failures listed are story 4 (the Schedules page UI), which is not part of this ticket's deliverable. I saw none for the store.

Minor observations, none enough to fail the ticket:
- `validate` rejects an unordered `days` list instead of normalising it. The ticket's phrase "stored in week order" is ambiguous, and a caller can sort before saving. (no rule)
- `edit` retries any OSError from `run_lock.hold` until the 10s timeout, so a missing project folder reports "lock held" after 10s. This follows from run_lock.hold_waiting's behaviour. (no rule)
- The atomic write, the 0600 tmp file and the fsync are sound, and a ScheduleFileError on load means nothing is written, which meets the level 3 data-loss concern. No LEVEL raise is needed.
- Rules: the store imports no browser or network code, and stepper/schedules/ sits under the packaged `stepper` namespace. (rule: CLAUDE.md: the unit suite is browser-free and network-free, and nothing here breaks that.)

STATUS: done
EVIDENCE: `python3 -m pytest stepper/tests/unit/test_schedule_store.py -q` printed `58 passed in 0.46s`; `git diff --stat cb9ba7a..c253c3b` lists only the three Touches files plus plan files.
REVIEW: PASS
