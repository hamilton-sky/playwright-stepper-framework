# Build the page shell, the Flows page and the Reports page

Type: task
Status: resolved
Blocked by: 04
Test first: yes
Level: 2
Story: pages
Reviewer: accessibility
Touches: stepper/ui/app.py, stepper/ui/templates/, stepper/ui/static/, stepper/tests/unit/test_ui_pages.py

The first two screens, and the shell every page shares. The look is the ORIGINAL mockups
in `plans/stepper-ui/design/mockups/` (`Flows.html`, `Reports.html`): dark `#18181B`
sidebar, light `#F6F6F4` content, blue `#2453D6` accent, Inter then the system font, mono
for flow and run names. The designer's class names, tokens, status icons and accessibility
notes in `plans/stepper-ui/design/DESIGN.md` and `plans/stepper-ui/design/styles.css` may
be reused; where they differ, colours and layout follow the mockups.

**Shell** — `base.html` with the sidebar (logo = icon B, nav Flows / Reports / Live, the
server address `127.0.0.1:<port>` and "local only", a theme toggle, a collapse button and a
Quit form posting to `/quit`), a skip link as the first focusable element, and
`aria-current="page"` on the active link. The favicon and the logo are ticket 04's
`stepper/ui/static/icon.svg` (icon B, new in ticket 04).
- Static files: one stylesheet, `stepper/ui/static/app.css` (new), and one small script,
  `stepper/ui/static/shell.js` (new), loaded in `<head>` so the theme applies before paint.
  No inline `<script>` and no inline event handlers (the CSP from ticket 04 forbids them):
  filter forms submit on change from `shell.js`, with a `<noscript>` Apply button.
- Theme: light and dark token sets in `app.css`, under `[data-theme="light"]`,
  `[data-theme="dark"]` and a `@media (prefers-color-scheme: dark)` block that applies when
  no `data-theme` is set. The toggle is `<button id="theme-toggle">`; `shell.js` sets
  `data-theme` on `<html>` and stores `light` or `dark` under the `localStorage` key
  `stepper.theme` (no key: follow `prefers-color-scheme`).
- Sidebar: `<button id="sidebar-toggle" aria-expanded="true">` toggles the class
  `sidebar-collapsed` on `<html>` (the icon rail: labels hidden, `aria-label`s kept,
  `aria-expanded` follows) and stores `collapsed` or `expanded` under the `localStorage` key
  `stepper.sidebar`; a `@media (max-width: 760px)` block makes it a top bar.
- These names are what spec.md § Stories, Story 2 lets a test read; keep them exactly.
- No web font, no CDN, no request leaving the machine. Reduced motion stops the spinner.

**Flows** — `GET /flows` (and `GET /` → 303 `/flows`) from `agent_api.list_flows()`:
grouped by component, each row a checkbox, the name (mono), title, domains as chips, the
valid/ready state ("Valid", "Not ready · web", "2 issues"), the last run (badge + relative
time, absolute in `title`) and a Run button. One form posting the ticked `flow` values to
`/runs`, with "Run selected"; each row's Run button posts its own `flow`. A flow that is
invalid or not ready has its Run button `aria-disabled` with the reason in `title`. The
flow name links to `/reports?flow=<name>`.

**Reports** — `GET /reports` from `agent_api.list_runs(flow=, status=, limit=200)`: newest
first, a status segmented filter and a flow select (plain GET form), each row the run's
badge, flow, start time, step counts with a decorative step bar, duration and a link to
`/runs/<run_id>`.

**Empty states** — no runs: Reports says so and points at Flows; no project folder
(`list_runs` answers an `error` from `NoProject`): Flows and Reports say to run
`stepper init <folder>`. Take the wording and markup from
`plans/stepper-ui/design/empty.html`.

`agent_api` calls block, so call them in Starlette's threadpool (a sync endpoint or
`run_in_threadpool`). Tests go in the new `stepper/tests/unit/test_ui_pages.py` (new),
against a temp project folder (`init_project`, `STEPPER_HOME`) holding a finished
`db_smoke` run folder written by a fixture (summary, results, one screenshot, run.log).

## Not in this ticket

- The run report page and the screenshot route: ticket 06.
- `POST /runs` and the Live page: ticket 08. `POST /quit`: ticket 09. Until then those
  forms post to routes that do not exist yet.

## Done when

- `python3 -m pytest stepper/tests/unit/test_ui_pages.py -q` passes, showing that with the
  cookie `GET /flows` and `GET /reports` are 200, name `db_smoke`, and the Reports page
  lists the fixture's run; `GET /reports?status=passed&flow=noop_smoke` lists none.
- In the same file: with no cookie each of `/`, `/flows`, `/reports`,
  `/static/app.css` (new above) is 403, and with `Host: evil.example:<port>` each is 400.
- In the same file: with a project holding no runs, Reports shows the empty state; with no
  project folder, made as spec.md § Stories, Story 2 says (`STEPPER_HOME` unset, cwd a temp
  folder, `stepper.bootstrap.project.is_source_checkout` patched to return False,
  `stepper_root=None`), Flows and Reports answer 200 and contain `stepper init`.
- In the same file: `/flows` has `id="theme-toggle"` and `id="sidebar-toggle"`;
  `/static/app.css` (new above) holds the three colours, `prefers-color-scheme: dark`,
  `[data-theme="dark"]`, `.sidebar-collapsed` and `max-width: 760px`;
  `/static/shell.js` (new above)
  holds `stepper.theme`, `stepper.sidebar`, `data-theme` and `sidebar-collapsed`.
- In the same file: no page or stylesheet loads anything from another origin (no `src=`,
  `href=`, `url(` or `@import` pointing at `http://` or `https://`), and no page has an
  inline `<script>` body or an `on*=` attribute.
- `pyrepnix check` exits 0 and prints `0 new` (every severity counts).

```check
$ python3 -m pytest stepper/tests/unit/test_ui_pages.py -q
prints passed
$ pyrepnix --no-color check
prints 0 new
```

## Reference

- spec.md § Stories, Story 2; § UI
- `plans/stepper-ui/design/mockups/Flows.html`, `plans/stepper-ui/design/mockups/Reports.html` (read-only)
- `stepper/tests/unit/test_run_tools.py` — `_fake_run()` shows a run folder's files (read-only)

## Answer

**Built**: `stepper/ui/app.py` (routes `/`, `/flows`, `/reports`; `ago`, `absolute`, `duration` template filters; `_flow_view`), `stepper/ui/templates/base.html`, `_empty.html`, `flows.html`, `reports.html`, `stepper/ui/static/app.css`, `stepper/ui/static/shell.js`, `stepper/tests/unit/test_ui_pages.py` (test-only commit f01209f first).

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_ui_pages.py -q`: 18 passed (with `stepper/tests/unit/test_ui_security.py`: 38 passed). Covers 200 + `db_smoke` + the run link on `/flows` and `/reports`, `?status=passed&flow=noop_smoke` listing none, 403 without cookie and 400 with a foreign Host for `/`, `/flows`, `/reports`, `/static/app.css`, the empty Reports state, the no-project case (`stepper init` on both pages), the two toggle ids, the CSS and JS needles, no external origin and no inline script or `on*=`.
- `pyrepnix --no-color check`: exit 0, `Result: healthy - 60 findings (0 new, 60 in baseline, 3 resolved)`.
- `python3 -m compileall -q stepper poms`: no output. `test_layer_contract.py`: 123 passed.
- Whole Test command: left to the conductor's gate.

**Decisions**:
- Flows and Reports detect "no project" by `list_runs(limit=1)` answering `error`; with no project Flows skips `list_flows` and shows the empty state.
- Per-row Run buttons sit in their own tiny forms, and the "Run selected" checkboxes use `form="run-selected"` (an empty form), because forms cannot nest. A flow that is invalid or not ready gets a `type="button" aria-disabled="true"` Run with the reason in `title` and a disabled checkbox; `shell.js` also cancels clicks on any `aria-disabled="true"` element.
- Status filter is radio buttons styled as a segmented control inside a plain GET form (`data-autosubmit`, submitted by `shell.js` on change, `<noscript>` Apply). Flow select options come from the runs list (a second unfiltered `list_runs` call only when a filter is set), not from `validate`-ing every flow.
- Status is shown as glyph plus word, never colour alone. Step bar widths use `style="flex:N"` (the CSP allows inline style; only script is forbidden).
- Sidebar nav has no Blocks link (the mockups' Blocks page is not in this plan); Live links to `/live` (ticket 08).
- Own colour tokens in `app.css` per the mockups (`#18181B`, `#F6F6F4`, `#2453D6`), not the designer's `styles.css` palette.

**Shortcuts taken**: Flows has no search box or per-site filter chips from the mockup (not in the ticket); the Reports list shows no screenshot thumbnails or "Allure" link. Add them when a ticket asks. The Reports flow select is limited to flows with at least one run (or the selected one).

**For later tickets**: 06 owns `/runs/<run_id>` (rows already link to it) and should extend `base.html` with `{% block content %}` and `active=` for the nav. 08 adds `/runs` POST and `/live` (the sidebar and Flows forms already point there; `active == "live"` is wired). 09 adds `/quit` (the sidebar form posts to it). `_page(request, name, active, **ctx)` in `app.py` is the render helper; `STATUSES` is a Jinja global.
