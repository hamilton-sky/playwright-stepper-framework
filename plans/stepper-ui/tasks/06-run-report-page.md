# Build the run report page, the screenshot route and the lightbox

Type: task
Status: open
Blocked by: 05
Test first: yes
Level: 3
Story: pages
Acceptance: python3 -m pytest plans/stepper-ui/acceptance/test_story_2_browse_flows_and_reports.py -q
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
