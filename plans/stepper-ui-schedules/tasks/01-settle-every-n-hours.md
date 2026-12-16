# Decide which values "every N hours" may take

Type: settle
Status: resolved
Blocked by: —
Test first: no
Level: 1

Settled in the plan by the user's decision in the brief (Decided, 2026-12-15): "every N
hours" takes only the divisors of 24. This ticket is kept as the record of that choice,
already resolved; no later ticket waits on it, and spec.md § Decisions ("Every N hours")
carries the same answer for the builders.

The fork, for the record. The three schedulers cannot all express every N:

- cron evaluates `*/N` within the hour field, so `0 */5 * * *` runs at 0, 5, 10, 15 and
  20 o'clock and then 0 again: a 4-hour gap at midnight (crontab(5), map.md sources).
- launchd's `StartCalendarInterval` takes a list of {Hour, Minute} entries, with the same
  limit; `StartInterval` (seconds) is anchored at load time, not at a clock time.
- Task Scheduler repeats a trigger every N hours (`Repetition`/`Interval`, map.md
  sources) with no midnight gap.

Options were:

- **A (chosen): N must divide 24 — 1, 2, 3, 4, 6, 8 or 12.** The runs fall at the same
  clock times every day from the `--at` anchor (default `00:00`).
- **B (rejected): any N from 1 to 23**, with an hourly OS job and a due check in `fire`.

## Done when

- The Answer names the option chosen and the exact set of allowed values.

## Reference

- spec.md § Decisions, "Every N hours"
- map.md § Decisions so far (the crontab, launchd and schtasks sources)

## Answer

Option A, decided by the user in the brief ("you have my second yes", 2026-12-15).
`every_hours` is one of 1, 2, 3, 4, 6, 8, 12. The runs are the daily times `at + k*N`
for k = 0 .. 24/N - 1 (mod 24 hours), `at` defaulting to `00:00`: `--every 6 --at 00:15`
runs at 00:15, 06:15, 12:15 and 18:15. Each backend writes exactly those times: a cron
hour list (`15 0,6,12,18 * * *`), a launchd array of {Hour, Minute} dicts, and a
schtasks daily `CalendarTrigger` starting at `at` with `Repetition` `Interval` `PT<N>H`
and `Duration` `PT<24-N>H` (the repetition's last launch falls at the end of its
duration, so `P1D` would double the next day's first run; map.md sources). Any other N is refused with
`error: --every must be one of 1, 2, 3, 4, 6, 8, 12` and nothing written.
