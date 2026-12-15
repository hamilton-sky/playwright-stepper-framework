# Add `stepper ui`: serve on 127.0.0.1, state file, --open, --stop and Quit

Type: task
Status: resolved
Blocked by: 08
Test first: yes
Level: 3
Story: runs
Acceptance: python3 -m pytest plans/stepper-ui/acceptance/test_story_3_only_the_person_who_launched_it_gets_in.py -q
Touches: stepper/ui/server.py, stepper/ui/app.py, stepper/ui/templates/, stepper/ui/static/, stepper/cli.py, stepper/tests/unit/test_ui_server.py, stepper/ui/security.py, stepper/tests/unit/test_ui_security.py

The command that runs it all. It binds the socket, makes the token, writes it to the state
file and starts the browser; `--open` reuses or starts a background server; `--stop` and
the Quit button end it. Level 3: it writes the launch token to disk and starts a detached
process.

**`stepper/ui/server.py`** (new)
- `state_dir()`: macOS `~/Library/Application Support/Stepper`; Windows `%APPDATA%\Stepper`;
  otherwise `$XDG_CONFIG_HOME/stepper` when that is an absolute path, else
  `~/.config/stepper`. `read_state(dir=None)` reads `ui.json` or None.
- `serve(*, port=0, max_parallel=3, open_browser=True, state_dir=None) -> int`:
  - refuse (exit 1, message naming `stepper ui --open`) when the state file names a server
    that answers its health check;
  - bind a socket on `127.0.0.1` only (port 0 picks a free one) and hand it to
    `uvicorn.Server(...).run(sockets=[sock])`, so nothing else can bind first; a port in use
    is a one-line error, exit 1 (uvicorn 0.54's `Server.run(sockets=...)` and
    `should_exit`: map.md § Decisions so far);
  - token = `secrets.token_urlsafe(32)`; `create_app(port=, token=,
    queue=RunQueue(max_parallel), on_quit=<sets server.should_exit>)`;
  - write `ui.json` (`pid`, `port`, `token`, `project`, `started_at`) with mode 0600 (create
    with `os.open(..., 0o600)`, write to a temp file in the same folder, `os.replace`);
  - once the server has started, open `http://127.0.0.1:<port>/?code=<CodeBook.mint()>`
    with `webbrowser` when `open_browser`, and print the address;
  - on exit (Quit, `--stop`, Ctrl-C, SIGTERM) the lifespan stops every run, and the state
    file is removed when it still holds this pid.
- `open_ui(*, state_dir=None) -> int`: when the state file's server answers
  `GET /api/health` (with the cookie), ask it for `POST /api/open-code` (cookie and
  `Origin` set) and open the URL it gives; print which project it serves. Otherwise delete
  a stale state file, start `[sys.executable, "-m", "stepper", "ui", "--no-browser"]`
  detached (POSIX `start_new_session=True`; Windows `DETACHED_PROCESS |
  CREATE_NEW_PROCESS_GROUP`, not `CREATE_NO_WINDOW`, which Windows ignores together with
  `DETACHED_PROCESS`: map.md § Decisions so far), stdin from `DEVNULL`, output to `ui.log`
  in the state dir, in the current folder; wait up to 15 s for a healthy state file, then
  open a code URL. Exit 1 with the log's last lines if it never comes up.
- `stop_ui(*, state_dir=None) -> int`: `POST /quit` to the running server; 0 when it went
  away, 0 with "not running" when there was none, removing a stale state file.
- Every HTTP call to the server goes through `stepper/engine/transport.py`'s
  `UrllibTransport`, which skips any `HTTP_PROXY` for loopback.

**`stepper/ui/app.py`** (new in ticket 04) — `POST /quit`: stops every run (`queue.shutdown()`), answers a
"Stepper has stopped" page, then calls `on_quit`. The sidebar's Quit form (ticket 05) asks
to confirm in `shell.js` when the Live count is above 0, saying the runs will be stopped.

**`stepper/ui/security.py`** (ticket 04's file; repair after the po's ruling in
`## Consulted (po)` below) — in `LocalOnly.__call__`, a GET whose `code` parameters are
present and none redeems (spent, expired or made up) is refused with 403 (reason "spent or
unknown code", no `Set-Cookie`) before the cookie check, whether or not a valid
`stepper_ui` cookie comes with it (spec.md Story 3: "the same code a second time ... is
refused with 403"). A GET with no `code` and every non-GET keep today's behaviour. Add the
cookie-plus-spent-code case to `stepper/tests/unit/test_ui_security.py`.

**`stepper/cli.py`** — add `ui` to `_COMMANDS` and to the module docstring; a `cmd_ui`
following `cmd_mcp` (lazy import; a missing starlette/uvicorn is a `CommandError` naming
`pip install 'playwright-stepper-framework[ui]'`); a `ui` sub-parser with `--port`
(default 0), `--max-parallel` (default 3, 1–8, otherwise an argparse error), `--no-browser`,
and one mutually exclusive group `--open | --stop | --install-launcher |
--uninstall-launcher` (the last two land in ticket 10; until then they print "not
available yet" and exit 2).

Tests go in the new `stepper/tests/unit/test_ui_server.py` (new). They point `state_dir`
at `tmp_path`, patch `webbrowser.open`, and run `serve` in a thread or a subprocess.

## Not in this ticket

- `--install-launcher` / `--uninstall-launcher` and the icons: ticket 10.
- docs/ui.md and the CLAUDE.md commands: ticket 11.

## Done when

- `python3 -m pytest stepper/tests/unit/test_ui_server.py -q` passes, showing that a
  served instance writes `ui.json` with mode 0600 on POSIX, answers its health check on
  127.0.0.1 with the cookie, and refuses a second `serve` with exit 1.
- In the same file: `open_ui` against the running server opens a `?code=` URL that the
  server redeems exactly once; `stop_ui` makes it exit, the state file is gone, and a second
  `stop_ui` answers 0 with "not running".
- In the same file: a state file naming a dead port is treated as stale by `open_ui`
  (patched to not really spawn) and deleted; `stepper ui --max-parallel 0` and
  `--max-parallel 9` are argparse errors; `"ui" in cli._COMMANDS`.
- `python3 -m pytest stepper/tests/unit/test_ui_security.py -q` passes, including a new
  case where one client that keeps cookies redeems a code (303), then sends the same code
  again with its valid `stepper_ui` cookie and gets 403 with no `Set-Cookie`, while a GET
  with that cookie and no `code` still gets 200; and
  `python3 -m pytest plans/stepper-ui/acceptance/test_story_3_only_the_person_who_launched_it_gets_in.py -q -k test_a_code_works_once_only`
  passes.
- `python3 -m pytest stepper/tests/unit/test_cli.py -q` passes, and `pyrepnix check`
  exits 0 and prints `0 new`. Every severity counts (spec.md § Decisions): the detached
  `Popen` and any test subprocess carry `# nosec <id> - <reason>`; tests read the token
  from the state file, never write one as a literal (B105).

```check
$ python3 -m pytest stepper/tests/unit/test_ui_server.py -q
prints passed
$ python3 -m pytest stepper/tests/unit/test_cli.py -q
prints passed
$ python3 -m pytest stepper/tests/unit/test_ui_security.py -q
prints passed
$ pyrepnix --no-color check
prints 0 new
```

## Reference

- spec.md § Stories, Stories 3 and 5; § Interfaces (the new `stepper/ui/server.py`, CLI); § Decisions ("Token in the URL", "One server per user")
- `stepper/cli.py` — `cmd_mcp` and its sub-parser are the pattern (read before changing)
- map.md § Decisions so far (XDG defaults)

## Answer

**Built**
- `stepper/ui/server.py` (new): `state_dir`, `read_state`, `serve`, `open_ui`, `stop_ui`, plus `_spawn` (the detached `Popen`, patchable in tests). All calls to the server go through `UrllibTransport`.
- `stepper/ui/app.py`: `POST /quit` was not in the code (ticket 04 never built it, only the sidebar form posts to it). Added it: `queue.shutdown()` off the loop, then the "Stepper has stopped" page, with `on_quit` as a background task so the page is sent before the server exits.
- `stepper/ui/templates/stopped.html` (new): the stopped page.
- `stepper/cli.py`: `ui` in `_COMMANDS` and the docstring, `cmd_ui`, `_parallel` (1 to 8), the `ui` sub-parser with the mutually exclusive `--open | --stop | --install-launcher | --uninstall-launcher`; the last two print "not available yet" on stderr and exit 2.
- `stepper/tests/unit/test_ui_server.py` (new, 14 tests); committed first as e743adc and failing on `ImportError: cannot import name 'server'`. I then fixed two mistakes in my own test (a health call that sent the cookie when it meant not to, and a header-name case).

**Proof**
- `python3 -m pytest stepper/tests/unit/test_ui_server.py -q` printed `14 passed` (state file 0600, health 403 without and 200 with the cookie on 127.0.0.1, a second `serve` returns 1 naming `stepper ui --open`; `open_ui` opens a `?code=` URL that redeems once (303 with set-cookie, then 403); `stop_ui` ends the server, the state file is gone, a second stop prints "not running" and returns 0; a dead-port state file is deleted by `open_ui` with `_spawn` patched; `--max-parallel 0` and `9` exit 2; `"ui" in cli._COMMANDS`).
- `python3 -m pytest stepper/tests/unit/test_cli.py -q` printed `49 passed`.
- `pyrepnix --no-color check` printed `Result: healthy - 60 findings (0 new, 60 in baseline, 3 resolved)`, exit 0.
- Also ran: `test_ui_security/pages/live/runs` 97 passed. A real `python -m stepper ui --no-browser` followed by `kill -TERM` left no `ui.json` and exited 143.
- Acceptance (not part of Done when): with `PYTHONUSERBASE=/root/.local` set, story 3 and 5 subprocess tests for serve, `--open`, Quit, `--stop`, the second-server refusal and the dead-state replacement pass; the remaining failures are the launcher tests (ticket 10), the `/runs` form tests that send a tuple list (httpx2, see learnings 08), and `test_a_code_works_once_only`, which I did not touch.

**Decisions**
- The state file is written after uvicorn reports `started`, by a helper thread, so a reader that finds it can already get a health answer. The browser opens from that same thread.
- SIGTERM: uvicorn re-raises a captured signal after it restores the previous handler, which would kill the process before the state file is removed; `serve` installs a SIGTERM handler raising `SystemExit` (main thread only) so the `finally` runs.
- The missing-dependency check in `cmd_ui` uses `importlib.util.find_spec` for starlette, jinja2 and uvicorn and is skipped for `--stop`; `serve` also catches an `ImportError` itself.
- No `SO_REUSEADDR` on the socket: it is not needed for port 0 and on Windows it lets another process share the port.

**Shortcuts taken**
- `--port` is not range checked in argparse; a bad value is the one-line bind error instead.
- `stop_ui` waits 15 s for the server to go away and then returns 1; it never kills the pid.
- `--install-launcher` / `--uninstall-launcher` are stubs (ticket 10 replaces them).

**For later tickets**
- Ticket 10: replace the two stub lines at the top of `cmd_ui` in `stepper/cli.py`.
- Acceptance tests that start `python -m stepper` set `HOME` to a temp folder, so on a host where Jinja2 and uvicorn live in the user site (`/root/.local` here) the child cannot import them; export `PYTHONUSERBASE=/root/.local` to run them.

## Review findings (round 1, floor guard)

floor guard: the diff weakens the bar instead of meeting it
skip: stepper/tests/unit/test_ui_server.py: pytest.importorskip("starlette")
skip: stepper/tests/unit/test_ui_server.py: pytest.importorskip("uvicorn")
skip: stepper/tests/unit/test_ui_server.py: @pytest.mark.skipif(os.name != "posix", reason="file modes are POSIX")
if a finding is intended, the ticket needs a line like: Floor: allow <category>

## Review fixes (round 1)

- `importorskip("starlette")` / `importorskip("uvicorn")`: removed. The `ui` extra is installed for this suite, so the imports of `stepper.ui.server` run unguarded and a missing dependency now fails loudly.
- `skipif(os.name != "posix")` on the state-file test: removed. The test now always runs; the 0600 mode assertion is made only when `os.name == "posix"` (the Done when says "on POSIX"), the keys and pid assertions run everywhere.
- Re-proved: `pytest test_ui_server.py test_cli.py -q` printed `63 passed`; `pyrepnix --no-color check` printed `0 new`.

## Review findings (round 2, acceptance tests)

the acceptance tests this ticket's `Acceptance:` line maps to it fail: `python3 -m pytest plans/stepper-ui/acceptance/test_story_3_only_the_person_who_launched_it_gets_in.py -q`. the tester wrote them from spec.md, so make them pass; you cannot change them. if one asks for something spec.md does not say, add `## Ask: po` naming the test and the spec line, and stop. the last lines:

..................................F...                                   [100%]
=================================== FAILURES ===================================
_________________________ test_a_code_works_once_only __________________________

    def test_a_code_works_once_only():
        client, _, codes = _guarded()
        code = codes.mint()
        assert client.get(f"/?code={code}").status_code == 303
>       assert client.get(f"/?code={code}").status_code == 403
E       AssertionError: assert 200 == 403
E        +  where 200 = <Response [200 OK]>.status_code
E        +    where <Response [200 OK]> = get('/?code=I65twN1G80NMtxZ-0k_L7GIuF0QwGoqmgOSQJUr_x9s')
E        +      where get = <starlette.testclient.TestClient object at 0x7f4fd96742f0>.get

plans/stepper-ui/acceptance/test_story_3_only_the_person_who_launched_it_gets_in.py:154: AssertionError
------------------------------ Captured log call -------------------------------
INFO     httpx2:_client.py:1085 HTTP Request: GET http://127.0.0.1:8765/?code=I65twN1G80NMtxZ-0k_L7GIuF0QwGoqmgOSQJUr_x9s "HTTP/1.1 303 See Other"
INFO     httpx2:_client.py:1085 HTTP Request: GET http://127.0.0.1:8765/?code=I65twN1G80NMtxZ-0k_L7GIuF0QwGoqmgOSQJUr_x9s "HTTP/1.1 200 OK"
=========================== short test summary info ============================
FAILED plans/stepper-ui/acceptance/test_story_3_only_the_person_who_launched_it_gets_in.py::test_a_code_works_once_only
1 failed, 37 passed in 1.56s

## Ask: po

Acceptance test `test_a_code_works_once_only` (plans/stepper-ui/acceptance/test_story_3_only_the_person_who_launched_it_gets_in.py:150) fails. Round 2 of review findings: it is the only remaining failure there (37 passed). The subprocess tests now pass.

Spec lines (spec.md Story 3, lines 110-112): "`GET /?code=<one-time code>` sets the cookie ... and redirects (303) ...; the same code a second time, an expired code (older than 120 s) or a made-up one is refused with 403."

Repro (the test):
```
client, _, codes = _guarded()          # one TestClient, which keeps cookies
code = codes.mint()
client.get(f"/?code={code}").status_code   # 303, sets stepper_ui
client.get(f"/?code={code}").status_code   # 200 here, test wants 403
```

Cause: the TestClient keeps the cookie the 303 set, so the second request carries a valid cookie. `LocalOnly.__call__` (stepper/ui/security.py lines 91-120) tries the code, finds it spent, falls through to the cookie check, which passes, so the request is served (200). With no cookie (a fresh client, which is what `test_ui_security.py::test_code_redeems_to_a_cookie_once` and learnings (04) use) the same request is 403. A real browser behaves like the shared client: after the first visit it holds the cookie.

Is the app or the test wrong? The spec sentence is unconditional ("the same code a second time ... is refused with 403"), so read literally the app is wrong: a spent code in the URL should be refused even when a valid cookie is present. The counter-reading is that a request with a valid cookie is authorised whatever the query holds, and a reloaded or bookmarked `?code=` URL should just work. Both readings are defensible, so this is a behaviour decision, not mine.

Options:
1. Spec literal: in `LocalOnly`, when a GET carries a `code` parameter that does not redeem, answer 403 before the cookie check (cookie or not). The acceptance test passes. The fix is in `stepper/ui/security.py` (ticket 04's file, outside this ticket's Touches), so the plan needs a ticket or a widened Touches.
2. Cookie wins: keep the app, and change the spec sentence to "with no valid cookie" and the acceptance test to use a fresh client. I cannot edit either.

I did not change code: the fix is outside Touches and the intent is the po's. All of ticket 09's own Done when bullets are unaffected (Answer above).

## Consulted (po)

**Question:**

Acceptance test `test_a_code_works_once_only` (plans/stepper-ui/acceptance/test_story_3_only_the_person_who_launched_it_gets_in.py:150) fails. Round 2 of review findings: it is the only remaining failure there (37 passed). The subprocess tests now pass.

Spec lines (spec.md Story 3, lines 110-112): "`GET /?code=<one-time code>` sets the cookie ... and redirects (303) ...; the same code a second time, an expired code (older than 120 s) or a made-up one is refused with 403."

Repro (the test):
```
client, _, codes = _guarded()          # one TestClient, which keeps cookies
code = codes.mint()
client.get(f"/?code={code}").status_code   # 303, sets stepper_ui
client.get(f"/?code={code}").status_code   # 200 here, test wants 403
```

Cause: the TestClient keeps the cookie the 303 set, so the second request carries a valid cookie. `LocalOnly.__call__` (stepper/ui/security.py lines 91-120) tries the code, finds it spent, falls through to the cookie check, which passes, so the request is served (200). With no cookie (a fresh client, which is what `test_ui_security.py::test_code_redeems_to_a_cookie_once` and learnings (04) use) the same request is 403. A real browser behaves like the shared client: after the first visit it holds the cookie.

Is the app or the test wrong? The spec sentence is unconditional ("the same code a second time ... is refused with 403"), so read literally the app is wrong: a spent code in the URL should be refused even when a valid cookie is present. The counter-reading is that a request with a valid cookie is authorised whatever the query holds, and a reloaded or bookmarked `?code=` URL should just work. Both readings are defensible, so this is a behaviour decision, not mine.

Options:
1. Spec literal: in `LocalOnly`, when a GET carries a `code` parameter that does not redeem, answer 403 before the cookie check (cookie or not). The acceptance test passes. The fix is in `stepper/ui/security.py` (ticket 04's file, outside this ticket's Touches), so the plan needs a ticket or a widened Touches.
2. Cookie wins: keep the app, and change the spec sentence to "with no valid cookie" and the acceptance test to use a fresh client. I cannot edit either.

I did not change code: the fix is outside Touches and the intent is the po's. All of ticket 09's own Done when bullets are unaffected (Answer above).

**Answer:**

The app is wrong. A GET that carries a `code` parameter which does not redeem (spent, expired or made up) is refused with 403, whether or not it also carries a valid `stepper_ui` cookie. Leave the acceptance test as it is.

Ruled by spec.md line 111-112 (Story 3): "the same code a second time, an expired code (older than 120 s) or a made-up one is refused with 403." That sentence has no cookie exception. The cookie exception is not written into the "no `stepper_ui` cookie" bullet (line 104) either, which only says what happens without a cookie.

The fix: in `LocalOnly.__call__` (stepper/ui/security.py, lines 93-106), when `codes` is non-empty and none of them redeems, refuse with 403 (reason "spent or unknown code", no Set-Cookie) before the cookie check. A GET with no `code` parameter keeps today's behaviour, and so does every non-GET.

What to do now: the fix is in ticket 04's file, which is outside ticket 09's Touches, so do not make it under ticket 09. Report back that the ruling is CODE WRONG and the change belongs in `stepper/ui/security.py`. The orchestrator or planner then either widens ticket 09's Touches to include `stepper/ui/security.py` (and `stepper/tests/unit/test_ui_security.py`, which should get a cookie-plus-spent-code case) or adds a small follow-up ticket for it. Which of those to use is a planning choice and does not change scope, because the spec already promises this behaviour. The rest of ticket 09's Done-when bullets stand as they are.

Cost to users: almost none. The 303 strips `code` from the redirect, so reloading the page after landing carries no code and keeps working on the cookie. Only re-opening the original code URL (history or bookmark) gets a 403. That fits the spec's own reason for one-time codes (line 268: "a used code is worthless"), and the 403 page already points to `stepper ui --open`.

## Review fixes (round 2, po ruling)

- `stepper/ui/security.py`: in `LocalOnly.__call__`, a GET with `code` parameters where none redeems now answers 403 ("spent or unknown code", no `Set-Cookie`) before the cookie check, with or without a valid cookie. A GET with no `code` and every non-GET are unchanged.
- `stepper/tests/unit/test_ui_security.py`: new `test_spent_code_is_403_even_with_a_valid_cookie` (one cookie-keeping client redeems a code, 303; the same code again gets 403 with no `Set-Cookie`; `/api/health` with that cookie is still 200). Committed first and failing (the second request was served, 303 from `/`), then the fix.
- Proof: `pytest test_ui_security.py test_ui_server.py test_cli.py -q` printed `84 passed`; `pytest plans/stepper-ui/acceptance/test_story_3_only_the_person_who_launched_it_gets_in.py -q` printed `38 passed` (including `test_a_code_works_once_only`); `pyrepnix --no-color check` printed `0 new`, exit 0.
