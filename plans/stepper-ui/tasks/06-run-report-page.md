# Build the run report page, the screenshot route and the lightbox

Type: task
Status: resolved
Blocked by: 05
Test first: yes
Level: 3
Story: pages
Acceptance: python3 -m pytest plans/stepper-ui/acceptance/test_story_2_browse_flows_and_reports.py -q --deselect plans/stepper-ui/acceptance/test_story_2_browse_flows_and_reports.py::test_every_page_has_the_theme_and_sidebar_toggles_and_assets
Touches: stepper/ui/app.py, stepper/ui/templates/, stepper/ui/static/, stepper/tests/unit/test_ui_pages.py

One run's report, as in `plans/stepper-ui/design/mockups/Run_report.html` (the
`sd_happy_path.html` mockup shows a filled-in one). Everything comes from
`agent_api.read_run(run_id, log_lines=200)` and `agent_api.screenshot(run_id, name)`.

- `GET /runs/{run_id}`: breadcrumb (Reports › run id), title row with the status badge and
  the flow name (mono), meta (start time, duration, browser when present), and a "Run
  again" form posting the flow to `/runs`.
  - Summary tiles: passed, failed, skipped/healed, and the success rate
    passed ÷ (passed + failed) as a meter with an `aria-label`.
  - A failure callout when `failures` is not empty: the first failed step's number,
    description and error, and its screenshot when it has one.
  - The steps table (`caption` for screen readers): number, description and action, status
    badge, duration, error under a failed row, `skip_reason` under a skipped one.
  - The screenshot gallery: thumbnails linking to the full image; a lightbox in
    `stepper/ui/static/lightbox.js` (new) that opens on click, closes on Escape and on its
    close button, moves with the arrow keys, and returns focus to the thumbnail. Without
    script the links still open the image.
  - The log tail in a dark mono panel.
  - A run with status `incomplete` (no `summary.json`, steps from `progress.jsonl`) shows
    the steps it has and says the run did not finish.
- `GET /runs/{run_id}/screenshots/{name}`: the PNG as a `FileResponse` with
  `Content-Type: image/png`, only through `agent_api.screenshot()`, which refuses a name
  with a path in it. Any `{"error": ...}` answer from `read_run` or `screenshot` is the 404
  error page.

Extend `stepper/tests/unit/test_ui_pages.py` (new in ticket 05) with the run report
cases; reuse its finished `db_smoke` fixture and give it one failed variant.

## Not in this ticket

- The live view of a run that is still going: ticket 08.
- `test_every_page_has_the_theme_and_sidebar_toggles_and_assets` in the Story 2 file: it
  requests `/live`, which ticket 08 builds, so ticket 08's `Acceptance:` line gates it
  (the product owner ruled the test right; see `## Consulted (po)`).
- Heal suggestions on the page: not in the mockups; not planned.

## Done when

- `python3 -m pytest stepper/tests/unit/test_ui_pages.py -q` passes, showing that with the
  cookie `GET /runs/<the fixture's run id>` is 200 and names every step's description, and
  `GET /runs/<id>/screenshots/<a listed name>` is 200 `image/png` with the file's bytes.
- In the same file: the failed variant's page shows the failure callout with the failed
  step's error and its screenshot; an incomplete run (only `progress.jsonl`) shows its steps.
- In the same file: an unknown run id, `GET /runs/<id>/screenshots/..%2Fsummary.json`
  and `GET /runs/<id>/screenshots/missing.png` are 404 with the error page; without the
  cookie the report page and a screenshot are 403, and with a foreign Host 400.
- `pyrepnix check` exits 0 and prints `0 new` (every severity counts).

```check
$ python3 -m pytest stepper/tests/unit/test_ui_pages.py -q
prints passed
$ pyrepnix --no-color check
prints 0 new
```

## Reference

- spec.md § Stories, Story 2; § Interfaces (routes)
- `plans/stepper-ui/design/mockups/Run_report.html`, `plans/stepper-ui/design/mockups/sd_happy_path.html` (read-only)

## Answer

Built: `stepper/ui/app.py` (routes `/runs/{run_id}` and `/runs/{run_id}/screenshots/{name}`, a `skipped` entry in `_STATUSES`, `FileResponse` import), `stepper/ui/templates/run.html` (new), `stepper/ui/static/lightbox.js` (new), `stepper/ui/static/app.css` (run report block appended), `stepper/tests/unit/test_ui_pages.py` (test-first commit; `PAGES` now holds the run page and a screenshot).

Proof:
- `python3 -m pytest stepper/tests/unit/test_ui_pages.py -q` printed `33 passed`: run page 200 naming both step descriptions, screenshot 200 `image/png` with the file's bytes, failed variant with callout, error and screenshot (twice: callout and gallery), incomplete run (progress.jsonl only) with "did not finish", 404 for unknown run, `..%2Fsummary.json`, `missing.png`, 403 without cookie and 400 with a foreign Host for the report page and a screenshot.
- `pyrepnix --no-color check` printed `Result: healthy - 60 findings (0 new, 60 in baseline, 3 resolved)`, exit 0.
- The test-first commit (`test(stepper-ui): 06 failing test`) failed 5 tests before the code.
- Acceptance file: 20 passed, 1 failed (`test_every_page_has_the_theme_and_sidebar_toggles_and_assets`, because `/live` is 404 until ticket 08).

Decisions: any `{"error"}` from `read_run` (including no project) is the 404 page. The success-rate meter is a `div role="meter"` with `aria-label`; with no passed or failed step it shows "-" and no meter. The lightbox is built by script on click over `a[data-lightbox]`, so without script the links open the image. Each thumbnail link has its own focus return. The "Run again" form posts `flow` to `/runs`, which ticket 08 handles.

Shortcuts taken: the `%2F` case is also 404 at routing (Starlette decodes it before matching), so the guard in `agent_api.screenshot` is proved by a direct call in `test_screenshot_refuses_a_name_with_a_path_in_it`. Resolver detail ("resolved by") and "Open flow" links from the mockup are left out: not in the ticket.

For later tickets: ticket 08 must add `/live` (the nav links to it, and one Story 2 acceptance test needs it) and the `POST /runs` the Run again form uses.


Review fixes (round 1, acceptance): no code change, on the product owner's answer under `## Consulted (po)`. The Story 2 file gives 20 passed, 1 failed, and the one failure is `test_every_page_has_the_theme_and_sidebar_toggles_and_assets` on its `/live` path only: `/live` is ticket 08's page, and the same test passes for `/flows`, `/reports` and the run page. Ticket 06 is done because every other Story 2 test passes. Reproduced fresh: `33 passed` in test_ui_pages.py, acceptance `1 failed, 20 passed`, `pyrepnix --no-color check` `0 new`.

For ticket 08: `GET /live` must render the shared shell (`#theme-toggle`, `#sidebar-toggle` with `aria-expanded="true"`, `/static/app.css`, `/static/shell.js`); the Story 2 test above checks it and turns green then.

Review fixes (round 2, acceptance): no code change. Round 2 repeats round 1's failure: the one test `test_every_page_has_the_theme_and_sidebar_toggles_and_assets`, failing only on `/live` (404, ticket 08's route). The product owner ruled under `## Consulted (po)` that ticket 06 is done when every other Story 2 test passes and builds no `/live` stub. Reproduced fresh: `33 passed` in test_ui_pages.py, acceptance `1 failed, 20 passed`, `pyrepnix --no-color check` `0 new`, exit 0.

## Review findings (round 1, acceptance tests)

the acceptance tests this ticket's `Acceptance:` line maps to it fail: `python3 -m pytest plans/stepper-ui/acceptance/test_story_2_browse_flows_and_reports.py -q`. the tester wrote them from spec.md, so make them pass; you cannot change them. if one asks for something spec.md does not say, add `## Ask: po` naming the test and the spec line, and stop. the last lines:


/home/claude/playwright-stepper-framework/plans/stepper-ui/acceptance/test_story_2_browse_flows_and_reports.py:173: AssertionError
------------------------------ Captured log call -------------------------------
INFO     stepper.main:main.py:247 Planned 6 steps
INFO     stepper.main:main.py:247 Planned 8 steps
INFO     stepper.main:main.py:247 Planned 16 steps
INFO     stepper.main:main.py:247 Planned 3 steps
INFO     stepper.main:main.py:247 Planned 1 steps
INFO     stepper.main:main.py:247 Planned 4 steps
INFO     stepper.main:main.py:247 Planned 2 steps
INFO     stepper.main:main.py:247 Planned 5 steps
INFO     stepper.main:main.py:247 Planned 8 steps
INFO     stepper.main:main.py:247 Planned 7 steps
INFO     stepper.main:main.py:247 Planned 2 steps
INFO     stepper.main:main.py:247 Planned 8 steps
INFO     stepper.main:main.py:247 Planned 7 steps
INFO     stepper.main:main.py:247 Planned 6 steps
INFO     stepper.main:main.py:247 Planned 3 steps
INFO     stepper.main:main.py:247 Planned 8 steps
INFO     stepper.main:main.py:247 Planned 10 steps
INFO     stepper.main:main.py:247 Planned 7 steps
INFO     stepper.main:main.py:247 Planned 10 steps
INFO     stepper.main:main.py:247 Planned 6 steps
INFO     stepper.main:main.py:247 Planned 6 steps
INFO     stepper.main:main.py:247 Planned 9 steps
INFO     stepper.main:main.py:247 Planned 5 steps
INFO     stepper.main:main.py:247 Planned 1 steps
INFO     stepper.main:main.py:247 Planned 1 steps
INFO     stepper.main:main.py:247 Planned 1 steps
INFO     stepper.main:main.py:247 Planned 2 steps
INFO     stepper.main:main.py:247 Planned 2 steps
INFO     stepper.main:main.py:247 Planned 1 steps
INFO     stepper.main:main.py:247 Planned 1 steps
INFO     stepper.main:main.py:247 Planned 1 steps
INFO     httpx2:_client.py:1085 HTTP Request: GET http://127.0.0.1:8765/flows "HTTP/1.1 200 OK"
INFO     httpx2:_client.py:1085 HTTP Request: GET http://127.0.0.1:8765/reports "HTTP/1.1 200 OK"
INFO     httpx2:_client.py:1085 HTTP Request: GET http://127.0.0.1:8765/live "HTTP/1.1 404 Not Found"
=========================== short test summary info ============================
FAILED plans/stepper-ui/acceptance/test_story_2_browse_flows_and_reports.py::test_every_page_has_the_theme_and_sidebar_toggles_and_assets
1 failed, 20 passed in 1.63s

## Ask: po

Test: `test_every_page_has_the_theme_and_sidebar_toggles_and_assets` in
`plans/stepper-ui/acceptance/test_story_2_browse_flows_and_reports.py` (line 173). It is the
only failure of that file (20 passed, 1 failed), reproduced fresh just now.

It requests `/live` along with `/flows`, `/reports` and the run page, and wants the theme
toggle, sidebar toggle, `app.css` and `shell.js` on each. `GET /live` is 404 because it is
ticket 08's route (spec.md Stories, Story 4, line 121 and the routes table, line 345). This
ticket's "Not in this ticket" names the live view as ticket 08, and its `Touches:` would
have to grow to cover a live page and the queue it reads. The run page itself passes the
same checks: the failure comes from `/live` alone.

What I checked: the other three paths in the test pass; `GET /live` returns 404 in the log.
Options:
1. Keep ticket 06's `Acceptance:` line but accept that this one test turns green only once
   ticket 08 resolves (the conductor's final acceptance run, ticket 12, covers it).
2. Move this test's mapping to ticket 08 (or 12) and drop it from ticket 06's gate.
3. Widen ticket 06 to a stub `/live` page with the shell: this builds ticket 08 early and
   conflicts with "Not in this ticket".
I recommend option 1 or 2. I did not guess and made no code change this round.

## Consulted (po)

**Question:**

Test: `test_every_page_has_the_theme_and_sidebar_toggles_and_assets` in
`plans/stepper-ui/acceptance/test_story_2_browse_flows_and_reports.py` (line 173). It is the
only failure of that file (20 passed, 1 failed), reproduced fresh just now.

It requests `/live` along with `/flows`, `/reports` and the run page, and wants the theme
toggle, sidebar toggle, `app.css` and `shell.js` on each. `GET /live` is 404 because it is
ticket 08's route (spec.md Stories, Story 4, line 121 and the routes table, line 345). This
ticket's "Not in this ticket" names the live view as ticket 08, and its `Touches:` would
have to grow to cover a live page and the queue it reads. The run page itself passes the
same checks: the failure comes from `/live` alone.

What I checked: the other three paths in the test pass; `GET /live` returns 404 in the log.
Options:
1. Keep ticket 06's `Acceptance:` line but accept that this one test turns green only once
   ticket 08 resolves (the conductor's final acceptance run, ticket 12, covers it).
2. Move this test's mapping to ticket 08 (or 12) and drop it from ticket 06's gate.
3. Widen ticket 06 to a stub `/live` page with the shell: this builds ticket 08 early and
   conflicts with "Not in this ticket".
I recommend option 1 or 2. I did not guess and made no code change this round.

**Answer:**

The test is right and stays as written. Spec.md Story 2 says the shell is on "every page", and the Goal line names "Live run" as one of the served pages. Requesting `/live` in this test therefore reads the spec correctly. The code that fails is the Live page, and ticket 08 builds it, not ticket 06.

Take option 1. Ticket 06 does not build `/live`, not even a stub: its "Not in this ticket" gives the live view to ticket 08, and a stub would be ticket 08's work done early. Keep ticket 06's `Acceptance:` line unchanged. Ticket 06 is done once every other test in the Story 2 file passes and the only failure is this test's `/live` path (the run page passes the same checks). Write that in ticket 06's Answer.

For the orchestrator: ticket 08's gate runs only the Story 4 file. Tell ticket 08's builder that `GET /live` must render the shared shell: `#theme-toggle`, `#sidebar-toggle` with `aria-expanded="true"`, `/static/app.css` and `/static/shell.js`. `test_every_page_has_the_theme_and_sidebar_toggles_and_assets` in the Story 2 file checks it. The conductor's acceptance run after every ticket resolves is the final gate, as ticket 12 says.

Quoted spec.md line (Story 2): "every page has `<button id="theme-toggle">` and `<button id="sidebar-toggle" aria-expanded="true">` in the sidebar, and loads `/static/app.css` and `/static/shell.js`". The Goal line says: "`stepper ui` serves a local web page (Flows, Reports, Run report, Live run)". The code that must change is the Live page, and it belongs to ticket 08.

## Review findings (round 2, acceptance tests)

the acceptance tests this ticket's `Acceptance:` line maps to it fail: `python3 -m pytest plans/stepper-ui/acceptance/test_story_2_browse_flows_and_reports.py -q`. the tester wrote them from spec.md, so make them pass; you cannot change them. if one asks for something spec.md does not say, add `## Ask: po` naming the test and the spec line, and stop. the last lines:


/home/claude/playwright-stepper-framework/plans/stepper-ui/acceptance/test_story_2_browse_flows_and_reports.py:173: AssertionError
------------------------------ Captured log call -------------------------------
INFO     stepper.main:main.py:247 Planned 6 steps
INFO     stepper.main:main.py:247 Planned 8 steps
INFO     stepper.main:main.py:247 Planned 16 steps
INFO     stepper.main:main.py:247 Planned 3 steps
INFO     stepper.main:main.py:247 Planned 1 steps
INFO     stepper.main:main.py:247 Planned 4 steps
INFO     stepper.main:main.py:247 Planned 2 steps
INFO     stepper.main:main.py:247 Planned 5 steps
INFO     stepper.main:main.py:247 Planned 8 steps
INFO     stepper.main:main.py:247 Planned 7 steps
INFO     stepper.main:main.py:247 Planned 2 steps
INFO     stepper.main:main.py:247 Planned 8 steps
INFO     stepper.main:main.py:247 Planned 7 steps
INFO     stepper.main:main.py:247 Planned 6 steps
INFO     stepper.main:main.py:247 Planned 3 steps
INFO     stepper.main:main.py:247 Planned 8 steps
INFO     stepper.main:main.py:247 Planned 10 steps
INFO     stepper.main:main.py:247 Planned 7 steps
INFO     stepper.main:main.py:247 Planned 10 steps
INFO     stepper.main:main.py:247 Planned 6 steps
INFO     stepper.main:main.py:247 Planned 6 steps
INFO     stepper.main:main.py:247 Planned 9 steps
INFO     stepper.main:main.py:247 Planned 5 steps
INFO     stepper.main:main.py:247 Planned 1 steps
INFO     stepper.main:main.py:247 Planned 1 steps
INFO     stepper.main:main.py:247 Planned 1 steps
INFO     stepper.main:main.py:247 Planned 2 steps
INFO     stepper.main:main.py:247 Planned 2 steps
INFO     stepper.main:main.py:247 Planned 1 steps
INFO     stepper.main:main.py:247 Planned 1 steps
INFO     stepper.main:main.py:247 Planned 1 steps
INFO     httpx2:_client.py:1085 HTTP Request: GET http://127.0.0.1:8765/flows "HTTP/1.1 200 OK"
INFO     httpx2:_client.py:1085 HTTP Request: GET http://127.0.0.1:8765/reports "HTTP/1.1 200 OK"
INFO     httpx2:_client.py:1085 HTTP Request: GET http://127.0.0.1:8765/live "HTTP/1.1 404 Not Found"
=========================== short test summary info ============================
FAILED plans/stepper-ui/acceptance/test_story_2_browse_flows_and_reports.py::test_every_page_has_the_theme_and_sidebar_toggles_and_assets
1 failed, 20 passed in 1.59s
