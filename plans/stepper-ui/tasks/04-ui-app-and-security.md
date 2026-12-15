# Create the stepper/ui package: app factory, local-only middleware, ui extra

Type: task
Status: resolved
Blocked by: 01
Test first: yes
Level: 3
Story: pages
Reviewer: security
Touches: stepper/ui/__init__.py, stepper/ui/app.py, stepper/ui/security.py, stepper/ui/templates/, stepper/ui/static/, pyproject.toml, requirements.txt, stepper/tests/unit/test_ui_security.py

Runs can execute code (the mac domain runs AppleScript, db runs SQL), so every route of the
UI is a boundary. This ticket makes the package and the one gate every request passes,
before any page exists.

**Package** — the new `stepper/ui/__init__.py` (new) holds only a docstring (the
packaging test needs the file). The new `stepper/ui/app.py` (new) has `create_app(*, port,
token, queue=None, stepper_root=None, on_quit=None) -> Starlette`. It stores its arguments
on `app.state`, sets up `Jinja2Templates` on `stepper/ui/templates/` (autoescape on, as
Starlette's default) and mounts `StaticFiles` for `stepper/ui/static/` at `/static`.
Starlette 1.7's `StaticFiles` raises `RuntimeError` at construction when that folder does
not exist (map.md § Decisions so far), so this ticket creates it with its first file: the
new `stepper/ui/static/icon.svg` (new), copied unchanged from
`plans/stepper-ui/design/icon-b.svg` (icon B, the brief's choice), which the error page
uses as its favicon. Use a lifespan, not `on_startup`. Imports of starlette and jinja2 stay inside `stepper/ui/`, so
`stepper` itself never needs the extra. Routes in this ticket:
- `GET /api/health` → `{"ok": true, "pid": os.getpid(), "project": <find_project() or null>}`.
- `POST /api/open-code` → `{"url": "http://127.0.0.1:<port>/?code=<CodeBook.mint()>"}`.
- An error page template, `error.html`, used by exception handlers for 404 and 500: it
  names the status, links to `/flows`, uses the `icon.svg` route under `/static` (new above)
  as its favicon, and never
  shows a traceback. Pages come in
  tickets 05, 06 and 08.

**Security** — the new `stepper/ui/security.py` (new) holds a pure-ASGI middleware
`LocalOnly(app, *, port, token, codes)` wrapping the whole app (static files included), and
`CodeBook(ttl_s=120)`:
1. `Host` must equal `127.0.0.1:<port>` or `localhost:<port>`, else 400 with a short plain
   text page. Starlette's `TrustedHostMiddleware` ignores the port, so do not use it.
2. A `GET` with `?code=` that `codes.redeem()` accepts (unused, younger than 120 s,
   compared with `secrets.compare_digest`) answers 303 to the same path without the `code`
   parameter and sets the cookie `stepper_ui=<token>`: `HttpOnly`, `SameSite=Strict`,
   `Path=/`, not `Secure` (plain http on loopback). A code is single use.
3. Otherwise the `stepper_ui` cookie must equal the token (`secrets.compare_digest`), else
   403 with a plain page that says to open Stepper from `stepper ui --open`. No app data.
4. `POST`, `PUT`, `PATCH`, `DELETE`: `Origin` must be `http://127.0.0.1:<port>` or
   `http://localhost:<port>`, else 403, even with the cookie.
5. Every response gets the headers listed in spec.md § Interfaces (CSP, `nosniff`,
   `Referrer-Policy: no-referrer`).
Refused requests are logged at INFO with method, path and reason, never the token or code.

**Dependencies**
- `pyproject.toml`: a `ui` extra, `["starlette>=1.0", "Jinja2>=3.1", "uvicorn>=0.30"]`; add
  `ui` to `all`; add `"playwright-stepper-framework[ui]"` and `"httpx2>=2.0"` (what
  Starlette's TestClient imports) to `test`. Package data: `"templates/*.html",
  "static/*.css", "static/*.js", "static/*.svg", "static/*.png", "static/*.ico"`.
- `requirements.txt`: pin `starlette==1.7.0`, `Jinja2==3.1.6`, `uvicorn==0.54.0`,
  `httpx2==2.13.1`, with a comment that CI's unit job needs them to collect the UI tests.

Tests go in the new `stepper/tests/unit/test_ui_security.py` (new), using
`TestClient(create_app(port=8765, token=T), base_url="http://127.0.0.1:8765")`.

## Not in this ticket

- The pages and the base layout: ticket 05 (Flows, Reports), 06 (Run report), 08 (Live).
- Binding to 127.0.0.1 and writing the token to the state file: ticket 09 (`server.py`).
- `POST /quit`: ticket 09.

## Done when

- `python3 -m pytest stepper/tests/unit/test_ui_security.py -q` passes, showing for
  `GET /api/health`: 200 with the cookie; 403 with no cookie and with a wrong one; 400
  with the cookie and `Host: evil.example:8765`, `Host: 127.0.0.1:9999` and
  `Host: 127.0.0.1`.
- In the same file: `POST /api/open-code` with the cookie and no `Origin`, or
  `Origin: http://evil.example`, is 403; with `Origin: http://127.0.0.1:8765` it is 200.
  A minted code redeemed by `GET /?code=` answers 303 without `code` in `Location` and a
  `Set-Cookie` holding `HttpOnly` and `SameSite=Strict`; the same code again, an unknown one
  and one older than 120 s are 403.
- In the same file: every response carries `Content-Security-Policy`; an unknown path with
  the cookie answers 404 with the error page and no traceback; `GET /static/icon.svg` (new
  above) with
  the cookie is 200 `image/svg+xml` and without it 403.
- `python3 -m pytest stepper/tests/unit/test_packaging.py -q` passes, and `pyrepnix check`
  exits 0 and prints `0 new` (every severity counts: tests make the token with `secrets`,
  never a string literal, which bandit reports as B105/B107).

```check
$ python3 -m pytest stepper/tests/unit/test_ui_security.py -q
prints passed
$ python3 -m pytest stepper/tests/unit/test_packaging.py -q
prints passed
$ pyrepnix --no-color check
prints 0 new
```

## Reference

- spec.md § Stories, Story 3; § Interfaces (routes, headers, the new `stepper/ui/security.py`); § Decisions ("Token in the URL")
- map.md § Decisions so far (Starlette 1.x facts)

## Answer

**Built**: `stepper/ui/__init__.py`, `app.py`, `security.py`, `templates/error.html`, `static/icon.svg` (copy of icon-b.svg); `pyproject.toml` (`ui` extra, `ui` in `all`, UI deps in `test`, package-data globs); `requirements.txt` (four pins); `stepper/tests/unit/test_ui_security.py` (test-only commit 4df6999 first).

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_ui_security.py stepper/tests/unit/test_packaging.py -q` printed `45 passed` (health 200/403/403/400 x3, origin cases, code flow incl. expired and reused, CSP on every response, 404/500 error pages without traceback, static icon 200 svg / 403).
- `pyrepnix --no-color check` printed `Result: healthy - 60 findings (0 new, 60 in baseline, 3 resolved)`.
- `python3 -m compileall -q stepper poms` exit 0.

**Decisions**: `create_app` takes an extra keyword `codes=None` and `CodeBook` an injectable `clock`, so tests can age a code without sleeping. The 500 handler adds the security headers itself, because Starlette's ServerErrorMiddleware sits outside `LocalOnly`. `CodeBook.redeem` compares every live code with `secrets.compare_digest`. Failed refusals log method, path and reason only.

**Shortcuts taken**: none.

**For later tickets**: `app.state` holds `port, token, queue, stepper_root, on_quit, codes, templates`. `error.html` is standalone; ticket 05's base layout may adopt it. A 405 or other HTTPException uses Starlette's default plain response (still gets the headers via `LocalOnly`). The cookie set by a redeemed code persists in a TestClient jar, so a "second use" test needs a fresh client.

## Review findings (round 1, floor guard)

floor guard: the diff weakens the bar instead of meeting it
skip: stepper/tests/unit/test_ui_security.py: pytest.importorskip("starlette")
skip: stepper/tests/unit/test_ui_security.py: pytest.importorskip("jinja2")
if a finding is intended, the ticket needs a line like: Floor: allow <category>

**Review fixes**: floor guard (round 1) flagged `pytest.importorskip("starlette")` and `("jinja2")` as skips. Removed both lines from `test_ui_security.py`; the imports are now plain, so a missing UI dependency fails collection instead of skipping (requirements.txt pins them for CI's unit job). Re-proved: `45 passed` for test_ui_security.py + test_packaging.py; `pyrepnix --no-color check` printed `0 new, 60 in baseline, 3 resolved`; compileall exit 0.
