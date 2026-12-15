# Build the page shell, the Flows page and the Reports page

Type: task
Status: open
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
