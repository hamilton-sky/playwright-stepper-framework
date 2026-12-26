# Compare two runs: a before and after UI check

## The choice that matters most

Stepper's page checks fail on every problem a page has, old ones included. To see what **your change** did, Stepper has to subtract the old problems from the new ones.

This plan says: run the same flow on the old version and on the new one, then compare the two **saved runs**. Stepper builds nothing and knows nothing about git, so it works for any app that has an address. The old run is kept, so it can be compared again and again until the old version changes.

The other way is one command that checks out both versions, builds them and picks the screens a change touches. It is less typing, but it depends on how one app is built.

shammai asked for this on 2026-12-26, with the improvements below, and said to start.

## Goal

You can see which UI and accessibility problems a change adds, which it fixes and what could not be compared, on phone, tablet and desktop, with the pictures side by side.

## Order

Four pull requests:

- PR 1: `stepper compare`, the command
- PR 2: the Compare page, and the same page saved as one file
- PR 3: the missing rules, steadier pictures and dark mode get their own plan if they grow; the rules are here
- PR 4: the three sizes from the UI, added after a walk through it on 2026-12-27

## Done when

1. (PR 1) `stepper compare BEFORE AFTER` lists new, fixed and still-there problems of `assert_layout`, `assert_accessible` and `assert_style`. It exits 0 with nothing new, 1 with a new problem, 2 when nothing is new but something was not compared, or the runs cannot be compared. Test: `pytest stepper/tests/unit/test_compare_runs.py`
2. (PR 1) One run id of a `run --viewports phone,tablet,desktop` stands for all its sizes, and each size is compared with the same size. A size only one side has is listed as not compared. Same file.
3. (PR 1) A problem whose element moved, or whose text changed in the same place, is still the same problem. One more of the same problem is new. Same file.
4. (PR 1) Never called fine: a check that only one run reached, a step that failed for another reason, an unfinished run, a check inside another step, and checks that ran with different rules. Each is listed with why. Same file.
5. (PR 1) Wrong input gets a clear error and exit 2: an unknown id, the same run twice, two different flows, runs with no page checks. Same file.
6. (PR 1) Runs saved before this change can still be compared, one size at a time or as a comma-separated list. Same file.
7. (PR 2) The UI's Compare page shows the result, the grouped problems and each pair of pictures, with a click to swap them in place. It saves as one HTML file holding only the screens that changed.
8. (PR 3) Four problems are caught that pass today, each shown on a page with the problem planted: different control heights in one row, a control height that is not on the project's list, something covering a control, and a control cut off, icon buttons included. A fifth rule, `controls-overlap`, sees controls placed with `position: absolute`. It is a rule of its own, because changing `overlap` would change the result of flows that run it today.
9. (PR 3) A flow that names no rules gets the same result as before: the new layout rules run only when a flow names them.
10. (PR 4) Run settings runs a flow on phone, tablet and desktop in one click. The three runs go one after another, each can be stopped, and the Compare page takes them as one set. It is refused for a flow with no browser and as a saved default. The list of runs to compare says each run's size, and a set with a failed size reads as failed.
11. After each pull request `pytest stepper/tests/unit/` has no failures and no new skips.

## Files

- `stepper/run_compare.py`: (PR 1) new, pairs the runs, the steps and the problems
- `stepper/cli.py`: (PR 1) the `compare` command
- `stepper/bootstrap/pipeline.py`: (PR 1) marks the runs that one `--viewports` command made
- `stepper/engine/reporter/run_report_reporter.py`: (PR 1) saves that mark in `metadata.json`
- `stepper/tests/unit/test_compare_runs.py`: (PR 1) new, lines 1 to 6
- `docs/compare-runs.md`: (PR 1) new, how to use it and what it does not prove
- `docs/statuses-and-exit-codes.md`: (PR 1) the command's exit codes
- `AGENTS.md`: (PR 1) the command, the module and the doc
- `CHANGELOG.md`: (each PR) an entry
- `stepper/ui/compare_view.py`: (PR 2) new, pairs the pictures and the problems of each page
- `stepper/ui/app.py`, `stepper/ui/templates/`, `stepper/ui/static/`: (PR 2) the page, the saved file and the links to them
- `stepper/run_compare.py`: (PR 2) also says which checks were compared and where on the page a problem is
- `docs/compare-runs.md`, `docs/ui.md`, `AGENTS.md`: (PR 2) the page
- `stepper/tests/unit/test_ui_compare.py`: (PR 2) new, line 7
- `stepper/engine/actions/layout_probes.js`, `stepper/engine/actions/measurement.py`: (PR 3) the layout rules
- `stepper/engine/actions/style.py`, `stepper/engine/actions/style_probes.js`: (PR 3) the control heights
- `stepper/book/chapters/rules.md`: (PR 3) that these rules must be named
- `stepper/tests/test_layout_in_browser.py`, `stepper/tests/test_style_in_browser.py`: (PR 3) the planted pages, in a browser
- `stepper/tests/unit/test_assert_layout.py`, `stepper/tests/unit/test_assert_style.py`: (PR 3) lines 8 and 9
- `stepper/ui/runs.py`, `stepper/ui/settings_view.py`, `stepper/ui/app.py`, `stepper/ui/compare_view.py`, `stepper/ui/templates/`, `stepper/ui/static/live.js`: (PR 4) line 10
- `stepper/agent_api.py`, `stepper/bootstrap/pipeline.py`, `stepper/domains/web/viewport.py`: (PR 4) `start_run` takes one named size and the set it belongs to
- `stepper/tests/unit/test_run_settings.py`, `test_ui_runs.py`, `test_ui_compare.py`, `test_start_run.py`, `test_viewport.py`: (PR 4) line 10

## What is stored

`metadata.json` gets `size_run` in runs made by `--viewports`: a group id, the size's name and the data row's number. Nothing else changes, and a run without it is a run on its own. An older Stepper ignores the key.

## Not included

- Picking the screens from a code change, or building the two versions.
- An MCP tool. An agent can use the command with `--json`.
- Opinions from a model: advice for a later version.
- A fixed clock, no animations and dark mode: they change how a run behaves, so they get their own plan.
- What `assert_accessible` lists as `needs_review`. It is in each run's report, and a person has to look.
- Two pages open at once, or two people comparing: the command only reads saved files.
