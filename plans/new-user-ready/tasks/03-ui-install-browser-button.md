# Show a "browser missing" notice with an Install browser button in the UI

Type: task
Status: open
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
