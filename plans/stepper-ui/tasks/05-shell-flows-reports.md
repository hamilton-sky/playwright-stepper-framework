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

## Answer (round 2, review fixes)

**Built**: `stepper/ui/app.py` (`_parse`, `duration`), `stepper/ui/static/app.css`, `stepper/ui/static/shell.js`, `stepper/ui/templates/base.html`, `stepper/ui/templates/flows.html`, `stepper/tests/unit/test_ui_pages.py` (test-only commit 89b930a first; 6 new tests failed, then passed).

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_ui_pages.py stepper/tests/unit/test_ui_security.py -q`: 59 passed.
- `pyrepnix --no-color check`: exit 0, `Result: healthy - 60 findings (0 new, 60 in baseline, 3 resolved)`.
- `python3 -m compileall -q stepper poms`: no output; `test_layer_contract.py`: 123 passed; `python3 stepper/main.py validate`: exit 0.
- Whole Test command: left to the conductor's gate.

**Review fixes**:
1. Focus ring: `.sidebar :focus-visible { outline-color: #8AA6F7; }` in `app.css`, both themes (about 8:1 on `#18181B`).
2. Option (a): `shell.js` stores the changed control (name, and value for a radio) in `sessionStorage` under `stepper.focus` before `form.submit()`, and focuses it again on the next load. Submit-on-change stays as the ticket says. Each arrow key still reloads, but focus and place are kept. Test: the script holds `sessionStorage`, `stepper.focus`, `.focus()`.
3. `_parse` converts an aware time to local naive; `duration` returns `-` for anything that is not a number. Test: a summary with `started_at` `...Z` and `total_duration_ms: "soon"` gives 200 on `/flows` and `/reports`.
4. The `aria-disabled` Run button now has `aria-label="Run <name>, unavailable"` and `aria-describedby` pointing at a visually hidden span holding the reason; a click copies the reason into an `aria-live` status paragraph (`#run-note`).
5. Constant names: theme toggle `aria-label="Dark theme"` with `aria-pressed`; sidebar toggle `aria-label="Sidebar"` with `aria-expanded`; `shell.js` no longer rewrites the label.
6. New tests for the invalid, unreadable and not-ready rows (via a patched `agent_api.list_flows`) and for the `aria-label` plus `.label` pairing on the nav links.
Also (round 2 minor): `<main id="main" tabindex="-1">` so the skip link moves focus everywhere.

**Decisions**: the flow-branch test patches `agent_api.list_flows` rather than building invalid flow files, so it exercises `_flow_view` alone.

**Shortcuts taken**: none.

**For later tickets**: none.

## Review findings (round 1, checkpoint, story review of pages)

FEATURE
- tickets met: 05 (every Done when bullet holds at HEAD; see EVIDENCE)
1. major stepper/ui/static/app.css (ticket 05): The keyboard focus ring on the sidebar is too faint in the default light theme. `:focus-visible` uses `var(--focus)` = `#2453D6`, but the sidebar is `#18181B` in both themes. That is a contrast of 2.77:1, below the 3:1 minimum for a focus indicator and UI component (WCAG 2.4.7, 1.4.11). It affects the skip link target, the brand and nav links, and the theme, collapse and Quit buttons. Dark theme is fine (`#8AA6F7` on `#0B0B0D` = 8.3:1). Fix: add a sidebar-scoped rule such as `.sidebar :focus-visible { outline-color: #8AA6F7; }` (or any colour at 3:1 or more against `#18181B`) that applies in both themes. (no rule)
2. major stepper/ui/static/shell.js and templates/reports.html (ticket 05): Auto-submit on `change` breaks keyboard use of the filters. `form.submit()` fires on every `change`. Arrow keys inside the status radio group, and arrow keys on the flow `<select>` in some browsers, each trigger a full page reload. Focus then drops to the top of the document, so a keyboard or screen-reader user gets one step per reload and loses their place (WCAG 3.2.2 on input, 2.4.3 focus order). The ticket mandates submit-on-change, so this is an open question for the builder: (a) keep it and restore focus after the reload, for example remember the control's name in `sessionStorage` and refocus the checked radio or select on load, or (b) keep the visible Apply button for keyboard users and submit only on pointer `click` or on Enter. Pick one and add a test or a note. (no rule)
3. major stepper/ui/app.py `ago()` and `duration()`, used from templates/flows.html and reports.html (ticket 05): One bad `summary.json` makes Flows and Reports answer 500. I probed it by writing `started_at: "2026-12-14T15:28:03Z"`. `datetime.now() - then` raises `TypeError` (aware minus naive), and both `/flows` (through `last_run`) and `/reports` returned 500. A string `total_duration_ms` also gives 500, because `ms < 60_000` raises `TypeError`. The reporter writes naive ISO times, but run folders are plain files that can be hand-edited, copied or truncated, and the UI is the place a person looks to find a broken run. Fix: in `_parse`, drop tzinfo, or use `datetime.now(then.tzinfo)`. Make `ago` and `duration` return `""` or `"-"` on any `TypeError` or `ValueError`. Add a unit test with an aware `started_at` and a non-numeric duration that expects 200. (no rule)
4. minor templates/flows.html (ticket 05): The accessible name is inconsistent between enabled and disabled Run buttons. Enabled buttons carry `aria-label="Run {{ f.name }}"`. The `aria-disabled` Run button has no `aria-label`, so a screen reader hears many identical "Run" buttons, and the reason sits only in `title`. Add the same `aria-label` ("Run <name>, unavailable") and put the reason in a visually hidden element referenced by `aria-describedby`, so touch and keyboard users can reach it. Clicking a disabled button also gives no spoken or visible feedback, so consider an `aria-live` note. (no rule)
5. minor templates/base.html and static/shell.js (ticket 05): The theme toggle has the fixed name "Switch colour theme" plus `aria-pressed`, which reads as an ambiguous state. The sidebar toggle changes its `aria-label` and also sets `aria-expanded`, so a screen reader announces both "Expand sidebar" and "collapsed". Keep a constant name ("Dark theme" with `aria-pressed`, "Sidebar" with `aria-expanded`) and drop the changing label. (no rule)
6. minor stepper/tests/unit/test_ui_pages.py (ticket 05): No test covers `_flow_view`'s invalid, unreadable and not-ready branches: the `aria-disabled` Run button, the `disabled` checkbox, or the "Not ready · web" and "N issues" text. Nothing checks the `.label` or `aria-label` pairing for the collapsed rail. Add one flow fixture per branch. (no rule)

Scope note: the diff also holds ticket 06 (`run.html`, `lightbox.js`, the run and screenshot routes). I did not review them, as instructed.

STATUS: fail
EVIDENCE: `python3 -m pytest stepper/tests/unit/test_ui_pages.py -q` printed "33 passed in 0.91s"; `pyrepnix --no-color check` printed "Result: healthy — 60 findings (0 new, 60 in baseline, 3 resolved)"; `python3 stepper/main.py validate` exited 0. Probe: `python3 /tmp/probe.py` (a temp project with `started_at` "…Z") printed "tz-aware 500 500" and "str dur 500". The focus contrast of 2.77:1 was computed from `#2453D6` on `#18181B`.
REVIEW: FAIL

FEATURE
- tickets met: 05 (all Done when bullets MET; the pytest and pyrepnix bullets re-run by me)
1. minor stepper/ui/static/shell.js (ticket 05): The Reports status filter is a group of radios that submits the form on `change`. Arrow-key navigation inside the group reloads the page on every keypress and drops focus back to the document. This is the ticket's own design (change-submit plus a `<noscript>` Apply), so I did not fail on it. Consider submitting on a debounce, or focusing the filter again after load. (rule: no rule)
2. minor stepper/ui/templates/flows.html (ticket 05): A disabled Run button (`aria-disabled="true"`) gives the reason only in `title`. Screen readers expose `title` inconsistently, and keyboard users never see it. Add a visible or `aria-describedby` hint, for example a `visually-hidden` span holding the reason. The ticket allows the `title` approach, so this is not a failure. (rule: no rule)
3. minor stepper/ui/templates/base.html (ticket 05): The skip link targets `#main`, but `<main>` has no `tabindex="-1"`. Some older browsers will not move focus there. Add `tabindex="-1"`. (rule: no rule)
4. minor stepper/ui/templates/base.html, flows.html (ticket 05, out of scope by the ticket's own text): `/live` and `POST /quit` are linked but have no route until tickets 08 and 09. The ticket says so, and `decisions.md` records it. (rule: no rule)

Accessibility focus checks. Nothing here is a blocker.
- Keyboard and focus: the skip link is the first focusable element and shows on focus. A global `:focus-visible` outline is set. The segmented radios are `opacity:0` rather than `display:none`, so they stay focusable, with a visible focus ring on the sibling span. The aria-disabled buttons are `type="button"` and stay focusable, and `shell.js` cancels their click.
- Accessible names: the icon-only controls (collapsed rail, theme, sidebar, Quit, per-row Run, checkboxes) all have `aria-label`. Nav links keep their `aria-label` when labels are hidden. Tables use `scope` on their headers, and the filter has a `legend` and a visually hidden select label.
- Nonvisual feedback: `aria-expanded` and the label follow the sidebar state, and `aria-pressed` follows the theme. Every badge and check state carries text. The decorative icons, step bar and glyphs are `aria-hidden`. Reduced motion stops the spinner.

Spec checks. The page assets are all in place: the mockup colours in `app.css`, the `localStorage` keys, `id="theme-toggle"` and `id="sidebar-toggle"`, and the `max-width: 760px` block. The CSP allows `style-src 'unsafe-inline'`, so the inline `flex:` styles on the step bar are permitted. There are no inline scripts or `on*` handlers and no external origins. The `/live` acceptance test is not part of this story.

STATUS: done
EVIDENCE: `python3 -m pytest stepper/tests/unit/test_ui_pages.py -q` printed "33 passed in 0.87s"; `pyrepnix --no-color check` printed "Result: healthy - 60 findings (0 new, 60 in baseline, 3 resolved)". I did not run the full gate: the conductor's note covers it, so the Test-command bullet counts as MET (conductor).
REVIEW: PASS
