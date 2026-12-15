# Add the Schedules page: list, add, edit, pause, resume, delete

Type: task
Status: resolved
Blocked by: 05, 07
Test first: yes
Level: 3
Story: pages
Builder: frontend
Reviewer: security
Acceptance: python3 -m pytest plans/stepper-ui-schedules/acceptance/test_story_4_manage_schedules_on_the_schedules_page.py "plans/stepper-ui-schedules/acceptance/test_story_3_delete_from_the_ui_with_a_confirmation.py::test_delete_routes_are_posts_behind_the_gate" -q
Touches: stepper/ui/app.py, stepper/ui/templates/base.html, stepper/ui/templates/schedules.html, stepper/ui/templates/schedule_form.html, stepper/ui/static/app.css, stepper/tests/unit/test_ui_schedules.py, stepper/tests/unit/test_ui_pages.py

The brief's Schedules page, in the sidebar with the same look as the other pages. All
logic is ticket 05's agent_api schedule functions; this ticket is the routes, the
templates and the form parsing. Level 3: a POST here installs an OS job that runs code on
the user's machine, so each form value is validated (by the store, through agent_api)
before anything is installed, and every route stays behind `LocalOnly`.

- `base.html`: a Schedules link between Reports and Live with a new `i-schedules` clock
  symbol, `aria-label="Schedules"`, `aria-current` when `active == "schedules"`, the
  label in `<span class="label">` like the others (so the collapsed rail keeps its name).
  Extend `test_collapsed_rail_nav_links_keep_a_name_and_a_label` in
  `test_ui_pages.py` to include it.
- Routes in `create_app` (spec.md § Interfaces): `GET /schedules`, `GET /schedules/new`,
  `POST /schedules`, `GET /schedules/{id}/edit`, `POST /schedules/{id}`,
  `POST /schedules/{id}/pause`, `POST /schedules/{id}/resume`,
  `POST /schedules/{id}/delete`. Bodies parsed as `start_runs` does (size cap,
  `max_num_fields`). An `{id}` that does not match `^[0-9a-f]{8}$` or is not in
  schedules.json is 404. Calls to agent_api run off the event loop.
- `schedules.html` (new): the list as spec.md § UI shows (label or id, `describe`,
  flows, Paused, next run with the `absolute` filter and a new `until` filter in app.py
  ("in 5 min", "in 9 h", "in 2 days"; `ago` only handles past times and says "just now" for any future one), last result as a status
  badge from `STATUSES` linking to `/runs/<run_id>` of its last run, or "Not run yet"),
  each with Edit, Pause or Resume, and Delete (a form posting to the delete route,
  which answers ticket 07's `confirm.html` and removes with `confirm=yes`). The empty and
  no-project states as spec.md § UI and Story 4. A `list_schedules` error (a broken
  schedules.json) shows the error message in a callout and no list.
- `schedule_form.html` (new): fields `label`, `flow` (a checkbox per flow from
  `agent_api.list_flows(check_ready=False)`), `kind` (radio), `at` (`type="time"`), `day`
  (checkboxes), `every_hours` (a select of 1, 2, 3, 4, 6, 8, 12, spec.md § Decisions). Each control has
  a visible label. A refusal from `add_schedule`/`update_schedule` re-renders the form
  with status 400, the error in a callout above the fields, and every value the user
  entered kept. Success is 303 to `/schedules`.
- Styles in `app.css` with the existing tokens, both themes.

## Not in this ticket

- Run now from the UI: not asked for; the Flows page's Run button runs flows now.
- The checks themselves (flow names, times, OS install): ticket 05's agent_api.

## Done when

- `python3 -m pytest stepper/tests/unit/test_ui_schedules.py -q` passes, with a temp
  `STEPPER_HOME`, a temp `HOME` and a fake `crontab` on `PATH`: `/schedules` lists a
  schedule with its next run time and last result link; the empty and no-project
  states; a valid POST adds one and the crontab gains its line; a bad time or an unknown
  flow answers 400 with the error and the entered values; edit replaces it; pause and
  resume flip it and its crontab line; delete confirms, then removes; an unknown id is
  404; no cookie 403 and a foreign Origin 403 on every POST.
- `python3 -m pytest stepper/tests/unit/test_ui_pages.py -q` passes with Schedules in the
  sidebar check.
- All existing tests still pass.

```check
$ python3 -m pytest stepper/tests/unit/test_ui_schedules.py stepper/tests/unit/test_ui_pages.py -q
prints passed
```

## Reference

- spec.md § Stories (Story 4), § Interfaces (UI routes, form fields), § UI (all Schedules mockups)
- spec.md § Decisions, "Every N hours"; stepper/ui/templates/reports.html (badges,
  time filters); stepper/ui/templates/flows.html (checkbox lists)

## Answer

**Built**: `stepper/ui/app.py` (the `until` filter, eight schedule routes, `_schedule_view`, `_schedule_fields`, `_schedule_args`); `stepper/ui/templates/base.html` (`i-schedules` clock symbol and the Schedules link between Reports and Live); new `schedules.html` and `schedule_form.html`; `stepper/ui/static/app.css` (rules appended at the end); `stepper/tests/unit/test_ui_schedules.py` (new, 40 tests, fake crontab first on PATH, temp HOME and STEPPER_HOME); `stepper/tests/unit/test_ui_pages.py` (Schedules added to the collapsed-rail check).

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_ui_schedules.py stepper/tests/unit/test_ui_pages.py -q` printed `77 passed`. The test-only commit d876870 failed first (`/schedules` was a 404).
- The ticket's acceptance command (story 4 plus the story 3 gate test) printed `28 passed`.
- `python3 -m pytest stepper/tests/unit/test_ui_*.py stepper/tests/unit/test_layer_contract.py -q` printed `312 passed`; `python3 -m compileall -q stepper poms` printed nothing; `pyrepnix check` printed `0 new, 60 in baseline`.
- Whole Test command: left to the conductor's gate.

**Decisions**:
- Every route checks the id with `[0-9a-f]{8}` (fullmatch) and then looks it up in `list_schedules`, so an unknown id is 404 before agent_api acts. Schedule answers carry no `code`, so refusals are mapped to 400 in the routes (not through `_refusal`).
- The form passes agent_api only what its kind uses (`days` for weekly, `every_hours` for every), so the always-posted select does not make a daily save fail. A non-numeric `every_hours` goes to the store as text, which words the refusal.
- The last-result badge shows the schedule's overall status and links to the first non-passed run that has a run_id (else the first run). A run id is linked only if it fullmatches the run folder name pattern; an entry with none shows the badge without a link.
- "No project" is detected as the Flows page does (`list_runs` error). A `list_schedules` error otherwise shows the callout and no list. `GET /schedules/new` with no project shows the no-project message.
- `until` says "in under a minute", "in N min", "in N h", "in N day(s)"; it returns "" for a past or unreadable time.
- Kept the empty state's "New schedule" button inside the empty card and hide the header button when there are no schedules, so it is not shown twice.

**Shortcuts taken**: The form shows all fields at once (no script to hide days or every-hours by kind); labels say which kind each is for. Not checked in a real browser at phone width; the rows reuse `.run`, which wraps. Upgrade if a designer wants kind-dependent fields.

**For later tickets**: Ticket 09 (docs) should list the Schedules page and its eight routes in `docs/ui.md`; the page needs no extra package. `agent_api.pause_schedule`/`resume_schedule` ignore `stepper_root` (they read the project from the environment), so the UI tests rely on `STEPPER_HOME`.
