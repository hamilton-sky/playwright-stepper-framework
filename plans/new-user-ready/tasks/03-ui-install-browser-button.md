# Show a "browser missing" notice with an Install browser button in the UI

Type: task
Status: resolved
Blocked by: 01
Test first: yes
Level: 3
Story: first-run
Builder: frontend
Reviewer: security
Acceptance: python3 -m pytest plans/new-user-ready/acceptance/test_story_4_install_the_browser_from_the_ui.py -q
Touches: stepper/ui/browser_install.py, stepper/ui/app.py, stepper/ui/templates/flows.html, stepper/ui/templates/base.html, stepper/ui/static/app.css, stepper/tests/unit/test_ui_browser_install.py, stepper/tests/unit/test_ui_pages.py

A user who lives in `stepper ui` sees "Not ready" on every web flow and has to go to a
terminal to fix it. This ticket adds a notice on the Flows page with a button that runs the
same install as `stepper install-browser` (spec.md § Story 4, § Decisions "What the UI checks
to show the notice", "How the UI shows progress"). It is level 3: a POST from the page starts
a process.

Add `stepper/ui/browser_install.py` (new): a `BrowserInstall` class, thread-safe (one lock),
holding at most one install:
- `start() -> bool`: `False` (and nothing started) when one is running; otherwise start a
  thread that calls `stepper.bootstrap.browser.install_browser(on_line=...)`, keeping the last
  30 lines, and return `True`.
- `status() -> dict`: `{"state": "idle" | "running" | "passed" | "failed", "tail": [...],
  "exit_code": int | None}`.
- `stop()`: terminate a running child (used at shutdown). It gets the child from
  `install_browser`'s `on_start` callback (ticket 01).

In `stepper/ui/app.py`:
- `create_app` keeps one `BrowserInstall` on `app.state` (a test may pass its own) and calls
  its `stop()` in the lifespan shutdown, next to `queue.shutdown`.
- `Route("/browser/install", ..., methods=["POST"])`: takes no form fields; `start()` →
  303 to `/flows`; already running → `error_page(request, 409, ...)` saying an install is
  already running. It sits behind the existing `LocalOnly` middleware like every route;
  add nothing that bypasses it.
- `flows_page`: pass the template the reasons from
  `stepper.domains.web.launch.browser_preflight()` (run in `asyncio.to_thread`) and
  `BrowserInstall.status()`. Look the function up through the module at call time
  (`from stepper.domains.web import launch` inside the handler, then
  `launch.browser_preflight()`), never `from ... import browser_preflight`, so a test's
  `monkeypatch.setattr("stepper.domains.web.launch.browser_preflight", ...)` takes effect
  (spec.md § Interfaces).

In `stepper/ui/templates/flows.html`, above the banner (and also when the project has no
flows): when there are reasons and no install is running, a callout with the reason text
and a `<form method="post" action="/browser/install">` with an "Install browser" button; while
running, a `role="status"` callout "Installing the browser..." with the output tail and a
`<meta http-equiv="refresh" content="2">` in the page head (add an empty `{% block head %}`
to `base.html`'s `<head>` for it); when it ended, "Browser installed" or "Browser install failed"
with the tail. Use the existing `callout` styles; add CSS only if needed.

Existing Flows page tests must not depend on whether this host has a browser: make the
`test_ui_pages.py` fixtures (or the tests that need it) replace
`stepper.domains.web.launch.browser_preflight`.

## Not in this ticket

- The install logic and its argv: ticket 01 (`stepper/bootstrap/browser.py`, new there).
- Any change to `stepper/ui/security.py`: the new route is covered by the existing gate.
- Showing the notice on pages other than Flows; `docs/ui.md`: ticket 06.

## Done when

- `python3 -m pytest stepper/tests/unit/test_ui_browser_install.py -q` passes. It covers, with
  `browser.install_command` replaced by a harmless command and `browser_preflight` faked:
  the notice and button show when the replaced `stepper.domains.web.launch.browser_preflight`
  reports a reason and not when it reports none;
  a signed-in POST `/browser/install` returns 303 to `/flows` and runs the replaced command
  once; a POST with no cookie returns 403 and a POST with a foreign `Origin` returns 403, and
  neither starts anything; a POST while running returns 409 and starts nothing; while running
  the page holds the refresh and the tail; after a non-zero exit the page says it failed and
  shows the tail; `stop()` ends a running child.
- `python3 -m pytest stepper/tests/unit/test_ui_pages.py stepper/tests/unit/test_ui_security.py -q`
  passes.

```check
# The conductor runs this block before review.
$ python3 -m pytest stepper/tests/unit/test_ui_browser_install.py -q
prints passed
$ python3 -m pytest stepper/tests/unit/test_ui_pages.py stepper/tests/unit/test_ui_security.py -q
prints passed
```

## Reference

- spec.md § Story 4, § Edge cases, § Interfaces (HTTP), § Decisions
- `stepper/ui/app.py` (`create_app`, `flows_page`, `start_runs`, `error_page`, `lifespan`),
  `stepper/ui/security.py` (read only: `LocalOnly`, `CodeBook`), `stepper/ui/runs.py` (how a
  child process is followed and stopped), `stepper/tests/unit/test_ui_security.py` and
  `test_ui_live.py` (how a signed-in POST is made in tests)

## Answer

**Built**: `stepper/ui/browser_install.py` (new: `BrowserInstall` with `start`, `status`, `stop`); `stepper/ui/app.py` (`create_app(..., browser_install=None)` keeps one on `app.state.browser_install` and stops it in the lifespan shutdown; `POST /browser/install`; `flows_page` passes `browser_reasons` and `browser_install`); `stepper/ui/templates/flows.html` (notice, button, running, installed and failed states; meta refresh in `{% block head %}`); `stepper/ui/templates/base.html` (empty `{% block head %}`); `stepper/tests/unit/test_ui_browser_install.py` (new, committed first as `c272ef8`; one later fix: the no-flows test's fake `list_flows` returns `{"flows": []}`); `stepper/tests/unit/test_ui_pages.py` (autouse fixture replacing `browser_preflight`). No CSS change: the existing `callout`, `callout--warn`, `callout--ok` styles were enough.

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_ui_browser_install.py -q`: `19 passed` (it failed first on the missing `stepper.ui.browser_install`).
- `python3 -m pytest stepper/tests/unit/test_ui_pages.py stepper/tests/unit/test_ui_security.py -q`: passed; run together with the new tests and acceptance story 4: `97 passed`. All `-k ui` unit tests: `379 passed`.
- `pyrepnix check --changed origin/main`: `0 findings (0 new, 0 in baseline)`. Whole Test command: left to the conductor's gate.

**Decisions**: `flows_page` stays a sync handler (Starlette runs it in a thread pool already), so `launch.browser_preflight()` is called directly there, still through the module at call time; an `asyncio.to_thread` wrapper would need the handler made async, which would put its other blocking calls on the event loop. `stop()` terminates the child, waits 5 s, then kills it; a stop that arrives before the child exists terminates it as soon as `on_start` fires. An exception from `install_browser` ends as `failed` with one tail line. After a failed install the page shows the failure, the reason(s) and the button again. The route is covered by `LocalOnly` with no change to `security.py`.

**Shortcuts taken**: `stop()` ends the `python -m playwright` process only, not a node grandchild it may have started; if an install is left running after shutdown, `runs.py`'s `_kill_tree` approach (process group) is the upgrade. The state resets on the next `start()`, so "Browser installed" stays on the page until the UI restarts or a new install starts.

**For later tickets**: ticket 06 owns `docs/ui.md` wording for the notice. Screenshots of the notice for the docs can be taken with `browser_preflight` faked.

Handoff: Flows page shows the notice and an Install browser button that POSTs to `/browser/install`, runs `stepper.bootstrap.browser.install_browser`, and follows it with a 2 s meta refresh; the app stops a running install at shutdown. The story `first-run` tickets 01-03 are resolved; init's flags and prompt are ticket 08.
