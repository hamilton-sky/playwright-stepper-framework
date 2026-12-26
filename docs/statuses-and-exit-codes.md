# Step statuses and exit codes

What a Stepper run reports, and what CI can rely on.

## The rule

**A step that did not do its job reports `failed`.** A missing element, a match
below the resolver's confidence gate, a click that did not land, a loop whose
items failed, an assertion with nothing to assert — all of these are `failed`.
Nothing that tried and could not is ever `passed`, `skipped` or `warned`.

## The five statuses

| Status | Means | Counted as a failure? |
|---|---|---|
| `passed` | the step did its job | no |
| `failed` | it did not — including a step that could not run as written | **yes** |
| `skipped` | deliberately not run: its `when:` was false, or there was no work (`ol_add_to_shelf` with nothing collected) | no |
| `healed` | the healer replaced a broken selector and the retry passed | no |
| `warned` | reserved; nothing produces it | — |

A **malformed** step — `scroll_to` with no element, `parallel` with no
sub-steps, `assert_text` with no `expected` — is `failed`, not `skipped`. It is a
fault in the workflow, and the exit code has to see it.

A malformed `when:` is a validation error and prevents the workflow from
starting. A `when:` that raises during a run fails the guarded step before
dispatch, including in sequential or parallel sub-steps. For example,
`element_exists` returns false for zero matches and raises if the selector
cannot be evaluated. `not` inverts a boolean result and propagates errors.

Use `all` when every condition must hold and `any` when one is enough.
With several predicate keys in the same object, the first registered matching
predicate determines the result. A sibling key does not add a second requirement.

An **empty result is not a failed one**. `paginate` reads each page with
`extract_data`: a page whose extraction passes with no items is the end of the
results, and the step passes. A page whose extraction *fails* (the selector timed
out, the page could not be read) fails the `paginate` step since 0.2.0. The error
names the page and how many pages and items came before it, and
`paginated_data` keeps those earlier items. Before 0.2.0 both cases passed, so a
selector broken by a redesign produced a green run with no data. A flow whose
last page has no matching elements at all sets `extract_config.allow_empty:
true`, which turns that page into an empty result.

## Exit codes

| Command | Exits 1 when |
|---|---|
| `run <workflow>` | any step is `failed` |
| `run <workflow> --data rows.json` | any step in **any row** is `failed` |
| `validate` | any workflow is malformed (unknown action, bad nesting, bad JSON) |
| `publish <run_id>...` | nothing was sent: an unknown or running run, no results repo set, no `--yes` without a terminal, or git refused. A run that is already there exits 0 ([separate-results.md](separate-results.md)) |
| `compare <before> <after>` | the newer run has a problem the older one does not. It exits 2 when nothing is new but something was not compared, or the runs cannot be compared ([compare-runs.md](compare-runs.md)) |

A `run` that was stopped exits with 130 after Ctrl-C and 143 after SIGTERM.

`validate` does **not** fail for a domain that is unready on this machine (no
browser installed, no credentials) — it marks that workflow `OK ?`. `run` is where
an unready domain becomes a refusal.

## The report

`success_rate = passed / (passed + failed)`. `skipped` is outside the divisor on
purpose: a step deliberately not run is neither a success nor a failure.

A whole run (`stepper runs`, `read_run`, the UI) is `passed`, `healed`, `failed`,
`empty` or `incomplete`. It is `incomplete` when no step failed and its report
cannot show that every step ran: there is no summary, there are fewer or more
steps recorded than the summary counts, or fewer than the flow it saved in
`flow.json` has. A run that stopped at a failed step is `failed`. The rule also
applies when an older report is read, so one that lost steps now says so.

A run is also `incomplete` when no step failed and one of these is true:

- **It never came to its end.** A run writes `finished.json` last, after its browser
  or connection is closed. A run killed before that has no such file. Reports from
  before `finished.json` existed do not need one: a summary that does says
  `needs_finished`.
- **Something failed outside the steps**, such as closing the browser or saving the
  results. The command exits 1 as well.
- **A report file is damaged**: `summary.json`, `results.json` or `flow.json` cannot
  be read or has the wrong shape, or a step has no known status. Only that run is
  affected; `stepper runs` still lists the others.

`problem` (in `read_run`, `run_flow` and `list_runs`, and on the run's page) says
which of these it was, with the run's secrets hidden. It is `null` when there is
nothing to say. A `failed` run can have one too, when something else also went wrong.

**A stopped run** is `incomplete` too. After SIGTERM or Ctrl-C a run starts no new step,
closes its browser or connection and writes `finished.json`; `problem` says that it was
stopped. `run_flow` stops a run this way at its time limit and when its call is
cancelled, the UI does when you press Stop, and a run that `run_flow`, `start_run` or the
UI started stops itself when that program is gone. One that has not ended after 5
seconds, for example because a step is stuck, is ended by force together with everything
it started, and then has no `finished.json`. A run that reached its end before the stop
keeps its result. A `stepper run` you start yourself depends on no other program.

A run that is still going reads `incomplete` until it ends. If `finished.json` itself
cannot be saved, for example because the disk is full, the run reads `incomplete`
although the command may exit 0.

A run started by `run_flow` or the UI stops before its first step when it cannot save
the tag its caller finds it by. So "the run did not start" means that no step ran.

## The healer

`--heal N` retries a step whose status is `failed` or `skipped`. A step that
reports `failed` for a missing element is therefore exactly what reaches the
healer; when the healed retry passes, the step is reported `healed`.

## Where this is enforced

| Test | Holds |
|---|---|
| `test_not_found_fails_the_step.py` | not-found and below-threshold elements fail; `when:` skips stay skips |
| `test_assertion_input_validation.py` | an assertion with nothing to assert fails |
| `test_for_each_item_action.py` | a loop reports its items' failures |
| `test_parallel_action.py` | `parallel` with no sub-steps fails |
| `test_failure_propagation.py` | no POM or glue action drops an interaction's result |
| `test_cli.py` | `run --data` exits on its rows' results |
| `test_run_finished.py` | a run that was killed or could not close is `incomplete` |
| `test_run_stop.py` | a stopped run starts no new step, closes and says so |
