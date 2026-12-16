# Add delete buttons, multi-select and the confirmation page to the UI

Type: task
Status: resolved
Blocked by: 06
Test first: yes
Level: 3
Story: pages
Builder: frontend
Reviewer: security
Acceptance: python3 -m pytest plans/stepper-ui-schedules/acceptance/test_story_3_delete_from_the_ui_with_a_confirmation.py -q --deselect "plans/stepper-ui-schedules/acceptance/test_story_3_delete_from_the_ui_with_a_confirmation.py::test_delete_routes_are_posts_behind_the_gate[/schedules/0badc0de/delete-data4]"
Touches: stepper/ui/app.py, stepper/ui/templates/confirm.html, stepper/ui/templates/reports.html, stepper/ui/templates/run.html, stepper/ui/templates/flows.html, stepper/ui/static/app.css, stepper/tests/unit/test_ui_deletes.py

The UI gets the deletes the brief asks for, each behind a confirmation page (spec.md §
Decisions, "Confirmation"). Every check lives in ticket 06's agent_api functions; the
routes only parse the form, confirm, call them and say what happened. Level 3: these
are POST routes that remove files, reachable by any page open in the user's browser.

In `create_app` (stepper/ui/app.py), add the four delete routes from spec.md §
Interfaces: `POST /reports/delete`, `POST /runs/{run_id}/delete`,
`POST /runs/{run_id}/screenshots/{name}/delete`, `POST /flows/{name}/delete`. They sit
behind `LocalOnly` like every route (no change to `stepper/ui/security.py`).
- Read the body the way `start_runs` does (the `MAX_FORM_BYTES` cap, `parse_qsl` with
  `max_num_fields`); `/reports/delete` takes 1 to 200 `run` fields, else 400.
- Without `confirm=yes`: answer `confirm.html` (new; extends `base.html`) with status
  200: a heading ("Delete 2 run reports?", "Delete screenshot cart.png?", "Delete flow
  my_check?"), the sentence that it cannot be undone, the list of what will go, and a
  form posting to the same path with the same fields plus `confirm=yes` (Delete,
  a new `btn--danger` class built on the `--failed-*` colour tokens) and a Cancel link back to where the user came from.
- With `confirm=yes`: call `agent_api.delete_run` / `delete_screenshot` / `delete_flow`
  off the event loop (`asyncio.to_thread`). On success 303 to `/reports`,
  `/runs/<run_id>` or `/flows`. A refusal is the error page with the reason as its
  message: 409 for `running` and `in_use`, 403 for `shipped`, 400 for `invalid`, 404
  for `not_found`. `/reports/delete` with some refused answers 409 with a page listing
  what was deleted and each refused id with its reason.
- Pages: `reports.html` gets a checkbox per run (`name="run"`, in a `delete-selected`
  form like `flows.html`'s `run-selected`) and a "Delete selected" button, and a Delete
  button per row; `run.html` gets a Delete button for the run and one per screenshot;
  `flows.html` a Delete button on each row whose `own` is true. Each button has an
  `aria-label` naming its item ("Delete report <run_id>"). Styles in `app.css` use the
  existing tokens (dark and light themes).

## Not in this ticket

- Deleting a schedule from the page: the Schedules page ticket reuses `confirm.html`.
- Any check on what may be deleted: ticket 06 (agent_api).

## Done when

- `python3 -m pytest stepper/tests/unit/test_ui_deletes.py -q` passes, with the
  `TestClient` setup of `test_ui_pages.py`: each route without `confirm` answers the
  confirmation page and deletes nothing; with `confirm=yes` it deletes and 303s to the
  page named above, and the item is gone from that page; a held `run.lock` gives 409; a
  shipped flow 403; a flow used by a schedule 409 naming it; a malformed id 400; an
  unknown one 404; no cookie 403, no or a foreign Origin 403, a foreign Host 400, for
  every delete route; the Flows page shows Delete only on a project flow.
- All existing tests still pass, including `test_ui_pages.py` and `test_ui_security.py`.

```check
$ python3 -m pytest stepper/tests/unit/test_ui_deletes.py stepper/tests/unit/test_ui_pages.py stepper/tests/unit/test_ui_security.py -q
prints passed
```

## Reference

- spec.md § Stories (Story 3), § Interfaces (UI routes), § UI (Reports, Confirm delete)
- stepper/ui/app.py (`start_runs`, `error_page`, `_page`); stepper/ui/templates/flows.html
  (the `form=` checkbox pattern); stepper/tests/unit/test_ui_pages.py (client fixtures);
  stepper/ui/security.py (read-only)

## Answer

### Built
- `stepper/ui/app.py`: four POST routes (`/reports/delete`, `/runs/{run_id}/delete`, `/runs/{run_id}/screenshots/{name}/delete`, `/flows/{name}/delete`), a shared body reader (64 KiB cap, `parse_qsl` max 200 fields), 403 and 409 in `_MESSAGES`, `_page` takes a `status_code`.
- `stepper/ui/templates/confirm.html` (new): confirmation page and the multi-delete result page. `reports.html`, `run.html`, `flows.html`: checkboxes, Delete selected, and per-item Delete buttons (outside the gallery `<a>` tags).
- `stepper/ui/static/app.css`: new rules appended at the end only (`btn--danger` and layout helpers).
- `stepper/tests/unit/test_ui_deletes.py` (new, written first in its own commit).

### Proof
- `python3 -m pytest stepper/tests/unit/test_ui_deletes.py stepper/tests/unit/test_ui_pages.py stepper/tests/unit/test_ui_security.py -q` printed `85 passed`.
- Test commit alone failed first: `23 failed, 2 passed`.
- Acceptance story 3: `22 passed, 1 failed`; the failure is the `/schedules/<id>/delete` row of the gate test, a route of the Schedules ticket.
- `pyrepnix check`: `0 new, 60 in baseline`.

### Decisions
- Confirm page lives at the same POST path; the Cancel link is fixed (`/reports`, the run page, `/flows`) rather than read from Referer.
- `/reports/delete`: if nothing was deleted and every refusal has one code, the plain error page with that status; otherwise a 409 result page listing deleted ids and each refused id with its reason. Duplicate ids are dropped.
- Delete without `confirm=yes` shows the confirmation for any id; refusals (400/404) come only on the confirmed request, since the agent_api functions hold all checks.

### Shortcuts taken
none

### For later tickets
- The Schedules page ticket reuses `confirm.html` (`heading`, `items`, `fields`, `back`, `action`; `_confirm_page` in `create_app`). Its `/schedules/{id}/delete` route is needed for the last row of the story 3 gate test to pass.
- Run `.shot` rule and the steps table were left alone for the parallel PR.

## Review findings (round 1, acceptance tests)

the acceptance tests this ticket's `Acceptance:` line maps to it fail: `python3 -m pytest plans/stepper-ui-schedules/acceptance/test_story_3_delete_from_the_ui_with_a_confirmation.py -q`. the tester wrote them from spec.md, so make them pass; you cannot change them. if one asks for something spec.md does not say, add `## Ask: po` naming the test and the spec line, and stop. the last lines:

......................F                                                  [100%]
=================================== FAILURES ===================================
_ test_delete_routes_are_posts_behind_the_gate[/schedules/0badc0de/delete-data4] _

env = namespace(tmp=PosixPath('/tmp/pytest-of-root/pytest-464/test_delete_routes_are_posts_b4'), home=PosixPath('/tmp/pytest...root/pytest-464/test_delete_routes_are_posts_b4/proj/schedules'), secret='as6FfXMf-z0PGajTYQchZyJq-RkQBeblI2O23trOVTM')
ui = <starlette.testclient.TestClient object at 0x7fd1c5ae0130>
secret = 'as6FfXMf-z0PGajTYQchZyJq-RkQBeblI2O23trOVTM'
path = '/schedules/26a31664/delete', data = {}

    @pytest.mark.parametrize("path,data", ROUTES)
    def test_delete_routes_are_posts_behind_the_gate(env, ui, secret, path, data):
        from starlette.testclient import TestClient
        from stepper.ui.app import create_app
        make_run(env.proj, RUN_A)
        project_flow("my_noop_flow")
        sid = add_cli(env, "db_smoke")
        path = path.replace("0badc0de", sid)
        # the route exists, and a GET is not a way to delete
>       assert post(ui, path, data).status_code == 200
E       AssertionError: assert 404 == 200
E        +  where 404 = <Response [404 Not Found]>.status_code
E        +    where <Response [404 Not Found]> = post(<starlette.testclient.TestClient object at 0x7fd1c5ae0130>, '/schedules/26a31664/delete', {})

plans/stepper-ui-schedules/acceptance/test_story_3_delete_from_the_ui_with_a_confirmation.py:218: AssertionError
------------------------------ Captured log call -------------------------------
INFO     httpx2:_client.py:1085 HTTP Request: POST http://127.0.0.1:8765/schedules/26a31664/delete "HTTP/1.1 404 Not Found"
=========================== short test summary info ============================
FAILED plans/stepper-ui-schedules/acceptance/test_story_3_delete_from_the_ui_with_a_confirmation.py::test_delete_routes_are_posts_behind_the_gate[/schedules/0badc0de/delete-data4]
1 failed, 22 passed in 1.88s

### Round 2 (plan repair)
- Re-verified with no code change: `python3 -m pytest stepper/tests/unit/test_ui_deletes.py stepper/tests/unit/test_ui_pages.py stepper/tests/unit/test_ui_security.py -q` printed `85 passed`; the repaired Acceptance command printed `22 passed, 1 deselected`. The `/schedules/<id>/delete` gate row moved to ticket 08.
