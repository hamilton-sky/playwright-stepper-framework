# Start runs from the page and stream their steps live

Type: task
Status: resolved
Blocked by: 06, 07
Test first: yes
Level: 3
Story: runs
Acceptance: python3 -m pytest plans/stepper-ui/acceptance/test_story_4_run_several_flows_and_watch_them_live.py plans/stepper-ui/acceptance/test_story_2_browse_flows_and_reports.py::test_every_page_has_the_theme_and_sidebar_toggles_and_assets -q
Touches: stepper/ui/app.py, stepper/ui/templates/, stepper/ui/static/, stepper/tests/unit/test_ui_live.py

Wire ticket 07's `RunQueue` into the app: the routes that start and stop runs, the
background task that ticks the queue, the live stream and the Live page
(`plans/stepper-ui/design/mockups/Live_run.html`). These routes start code on the
machine, so they are level 3; `LocalOnly` (ticket 04) already guards them, and this ticket
adds the checks on their input.

**App** — `create_app` makes `RunQueue(stepper_root=stepper_root)` when `queue` is None.
Its lifespan starts one task that calls `queue.tick()` in a worker thread every 0.25 s,
and calls `queue.shutdown()` on exit.

**Routes**
- `POST /runs`: form field `flow`, repeated, 1 to 20 values → `queue.submit(names)` → 303 to
  `/live`. No `flow`, more than 20, or a name `submit` refuses → 400 error page. `QueueFull`
  → 429 error page. A well-formed name with no such workflow is queued and ends
  `not_started` with `start_run`'s "no workflow named" error.
- `POST /jobs/{job_id}/stop` → `queue.stop()` → 303 to `/live`; False → 404 error page.
- `GET /live`: every job from `queue.snapshot()`, each a `<section data-job="<job_id>"
  data-state="<job state>">` with the flow (mono), a state badge, the latest screenshot, a
  live log panel, a Stop form for a queued or running job, and a link to `/runs/<run_id>`
  once it has one. Its steps are an `<ol>` of `<li data-step="<num>" data-state="...">`,
  one per top-level step of the flow (`agent_api.read_flow(flow)["flow"]["steps"]`, with
  their descriptions): a step with a row in `read_run` has that row's status; in a running
  job the first step without a row is `running`; every other step without a row is
  `waiting`. This is the observable contract in spec.md § Stories, Story 4; keep the
  attribute names exactly. No jobs → an empty state linking to Flows.
  `/live` renders the shared shell like every page (spec.md § Stories, Story 2):
  `<button id="theme-toggle">`, `<button id="sidebar-toggle" aria-expanded="true">`,
  and the links to `stepper/ui/static/app.css` and `stepper/ui/static/shell.js` the shell
  template already carries. The Story 2 test
  `test_every_page_has_the_theme_and_sidebar_toggles_and_assets` checks it, through this
  ticket's `Acceptance:` line.
- `GET /live/stream`: `StreamingResponse`, `media_type="text/event-stream"`,
  `Cache-Control: no-cache`. Frame each event as `event: <name>\ndata: <json>\n\n`. First
  one `state` event with every job and every step so far. Then every 0.5 s: a `job` event
  when a job's state or run id changes, a `step` event per step not sent yet, a `log` event
  with new log lines. A `: ping` comment every 15 s. When `queue.active()` is False and
  every final state has been sent, send `end` and return. Steps, log lines and the latest
  screenshot come only from `agent_api.read_run(run_id, log_lines=50)` (ticket 02's
  `progress.jsonl` fallback). The step count comes from `agent_api.read_flow(flow)`.
  Call both in the threadpool.

**Page script** — the new `stepper/ui/static/live.js` (new) opens an `EventSource` on
`/live/stream`, updates the page per event, de-duplicates steps by `(job_id, num)` (a
reconnect re-sends the full state), and calls `close()` on `end`, since `EventSource`
otherwise reconnects for ever (map.md § Decisions so far, MDN). It moves each
`<li data-state>` by the same rule the server renders with. Announce a run's end in an `aria-live="polite"` region. The Live nav link
shows the number of active jobs.

Tests go in the new `stepper/tests/unit/test_ui_live.py` (new), `with TestClient(app)` so
the lifespan runs, `STEPPER_HOME` pointed at an `init_project` folder.

## Not in this ticket

- The command that serves the app, `--max-parallel`, Quit: ticket 09.
- Variables or env for a run from the page: not in scope (spec.md § Scope).

## Done when

- `python3 -m pytest stepper/tests/unit/test_ui_live.py -q` passes, showing that
  `POST /runs` with `flow=db_smoke&flow=noop_smoke` (cookie and `Origin` set) is 303 to
  `/live`, and reading `/live/stream` to its `end` event yields `step` events for both
  runs: every step of each run's final `read_run`, each run ending `passed`.
- In the same file: `GET /live` with a fake queue whose `snapshot()` names a running
  `noop_smoke` job and a run folder holding one `progress.jsonl` line renders
  `data-step="1" data-state="passed"`, `data-step="2" data-state="running"` and
  `data-step="3" data-state="waiting"`.
- In the same file: `GET /live` with the cookie is 200; `POST /runs` with no flow, with
  `flow=../x`, or with 21 flows is 400; with a full queue (a `RunQueue` whose
  `max_queued` is 1 and a fake start) 429; `POST /jobs/nope/stop` is 404.
- In the same file: without the cookie, `GET /live`, `GET /live/stream` and `POST /runs` are
  403; `POST /runs` with the cookie and `Origin: http://evil.example` is 403 and queues
  nothing; with a foreign Host, 400.
- `pyrepnix check` exits 0 and prints `0 new` (every severity counts).

```check
$ python3 -m pytest stepper/tests/unit/test_ui_live.py -q
prints passed
$ pyrepnix --no-color check
prints 0 new
```

## Reference

- spec.md § Stories, Story 4; § Interfaces (routes, stream events, "A job")
- `plans/stepper-ui/design/mockups/Live_run.html`, `plans/stepper-ui/design/live.html` (read-only)

## Answer

**Built**
- `stepper/ui/app.py`: `create_app` builds `RunQueue(stepper_root=...)` when `queue` is None; the lifespan runs one task calling `queue.tick()` in a worker thread every 0.25 s and calls `queue.shutdown()` on exit. Routes `POST /runs`, `POST /jobs/{job_id}/stop`, `GET /live`, `GET /live/stream`. 400 and 429 added to `_MESSAGES`; `error_page` takes an optional message. `_page` passes `live_count` (queued + running jobs) to every page.
- `stepper/ui/templates/live.html` (new), `base.html` (Live link carries a count badge and an `id`), `stepper/ui/static/live.js` (new), `stepper/ui/static/app.css` (live styles, `[hidden]`).
- `stepper/tests/unit/test_ui_live.py` (new, 17 tests), committed first and failing (404 on `/runs`).

**Proof**
- `python3 -m pytest stepper/tests/unit/test_ui_live.py -q` printed `17 passed`: `POST /runs` with `flow=db_smoke` and `flow=noop_smoke` is 303 to `/live`; reading `/live/stream` to `end` gives, for each run, steps equal to its final `read_run` steps, each run `passed` (real runs, about 3 s).
- Same file: fake queue with a running `noop_smoke` job and a one-line `progress.jsonl` renders `data-step="1" data-state="passed"`, `data-step="2" data-state="running"`, `data-step="3" data-state="waiting"`.
- Same file: `GET /live` 200; `POST /runs` with no flow, `flow=../x` (real RunQueue) and 21 flows is 400; full real queue 429; `POST /jobs/nope/stop` 404.
- Same file: without the cookie `/live`, `/live/stream`, `POST /runs` are 403; evil Origin 403 and nothing queued; foreign Host 400.
- `pyrepnix --no-color check` printed `Result: healthy - 60 findings (0 new, 60 in baseline, 3 resolved)`, exit 0.
- Also run: test_ui_pages, test_ui_security, test_ui_runs with test_ui_live: `97 passed`. `node --check stepper/ui/static/live.js` ok. `python3 -m compileall -q stepper poms` exit 0.
- Whole Test command: left to the conductor's gate.

**Decisions**
- `POST /runs` parses the urlencoded body itself (`parse_qsl`, 64 KiB cap, 200 fields) instead of `request.form()`: Starlette's form parsing needs `python-multipart`, which the `ui` extra does not list and `pyproject.toml` is Shared.
- The stream reads the queue snapshot after `queue.active()`; it ends only when `active()` was False before that snapshot and every state in it is final, so the final state and every final step have been sent before `end`. A finished job is re-read only if its (state, run_id) changed (a stopped job gets its run id after the kill).
- `read_run` and `read_flow` errors or exceptions for one job become an empty view with a logged warning; they never fail the page or stream.
- The Live nav count is rendered server-side on every page from `queue.snapshot()` and updated by `live.js` on the Live page only (other pages hold no stream).
- `live.js` reloads the page once (guarded 5 s in sessionStorage) if the stream names a job the page has no section for (a job started in another tab).

**Shortcuts taken**
- Log de-duplication drops the longest overlap of the last 50 lines; a log whose new lines repeat the previous tail verbatim loses those lines. Worth upgrading if `progress`/log gets a line counter.
- `: ping` fires every 15 s of stream life regardless of other events (harmless extra comments).
- The page script was not exercised in a browser here (node syntax check only); the reviewer judges it in a browser per the spec.
- The progress meter is a plain styled span inside a `role=progressbar` div.

**For later tickets**
- Ticket 09 owns `POST /quit` (base.html's Quit form posts to it) and the serve command; a graceful uvicorn shutdown waits on open `/live/stream` connections until they end, so 09 may need a short `timeout_graceful_shutdown`.
- On this host, `httpx2` rejects `data=[("flow", ...), ("flow", ...)]` (list of tuples) with `TypeError: sequence item 0: expected a bytes-like object`, so acceptance `test_post_runs_queues_one_run_per_flow_and_redirects_to_live` and `test_db_smoke_and_noop_smoke_together_arrive_over_the_stream_and_pass` fail inside the test client before reaching the app; `data={"flow": [..]}` works and my tests use it. Not an app defect, and the acceptance files cannot be changed by a builder.
- Story 3's `test_the_server_listens_on_127_0_0_1_only` and `test_a_code_works_once_only` fail until ticket 09 (they need `stepper/ui/server.py`).

## Review findings (round 1, acceptance tests)

the acceptance tests this ticket's `Acceptance:` line maps to it fail: `python3 -m pytest plans/stepper-ui/acceptance/test_story_4_run_several_flows_and_watch_them_live.py plans/stepper-ui/acceptance/test_story_2_browse_flows_and_reports.py::test_every_page_has_the_theme_and_sidebar_toggles_and_assets -q`. the tester wrote them from spec.md, so make them pass; you cannot change them. if one asks for something spec.md does not say, add `## Ask: po` naming the test and the spec line, and stop. the last lines:

    raise exc
/usr/local/lib/python3.13/site-packages/starlette/_exception_handler.py:42: in wrapped_app
    await app(scope, receive, sender)
/usr/local/lib/python3.13/site-packages/starlette/routing.py:62: in app
    response = await f(request)
               ^^^^^^^^^^^^^^^^
/home/claude/playwright-stepper-framework/stepper/ui/app.py:381: in start_runs
    async for chunk in request.stream():
/usr/local/lib/python3.13/site-packages/starlette/requests.py:242: in stream
    message = await self._receive()
              ^^^^^^^^^^^^^^^^^^^^^
/usr/local/lib/python3.13/site-packages/starlette/testclient.py:302: in receive
    body = request.read()
           ^^^^^^^^^^^^^^
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 

self = <Request('POST', 'http://127.0.0.1:8765/runs')>

    def read(self) -> bytes:
        """
        Read and return the request content.
        """
        if not hasattr(self, "_content"):
            assert isinstance(self.stream, typing.Iterable)
>           self._content = b"".join(self.stream)
                            ^^^^^^^^^^^^^^^^^^^^^
E           TypeError: sequence item 0: expected a bytes-like object, tuple found

/usr/local/lib/python3.13/site-packages/httpx2/_models.py:488: TypeError
=============================== warnings summary ===============================
plans/stepper-ui/acceptance/test_story_4_run_several_flows_and_watch_them_live.py::test_post_runs_queues_one_run_per_flow_and_redirects_to_live
plans/stepper-ui/acceptance/test_story_4_run_several_flows_and_watch_them_live.py::test_db_smoke_and_noop_smoke_together_arrive_over_the_stream_and_pass
  /usr/local/lib/python3.13/site-packages/httpx2/_models.py:423: DeprecationWarning: Use 'content=<...>' to upload raw bytes/text content.
    headers, stream = encode_request(

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
=========================== short test summary info ============================
FAILED plans/stepper-ui/acceptance/test_story_4_run_several_flows_and_watch_them_live.py::test_post_runs_queues_one_run_per_flow_and_redirects_to_live
FAILED plans/stepper-ui/acceptance/test_story_4_run_several_flows_and_watch_them_live.py::test_db_smoke_and_noop_smoke_together_arrive_over_the_stream_and_pass
2 failed, 17 passed, 2 warnings in 1.73s

## Attempt note (round 2)

Reproduced: the two acceptance failures (`test_post_runs_queues_one_run_per_flow_and_redirects_to_live`, `test_db_smoke_and_noop_smoke_together_arrive_over_the_stream_and_pass`) both call `client.post("/runs", data=[("flow", ...), ("flow", ...)])`. On this host (starlette 1.7.0 TestClient over httpx2 2.13.1) any handler that reads the request body fails when `data` is a list of tuples: a minimal Starlette app with `await request.body()` raises `TypeError: sequence item 0: expected a bytes-like object, tuple found` in `httpx2/_models.py` `read()`, before any app code sees a byte. `data={"flow": [...]}` works. The app cannot receive the flows through that client, so no change under `stepper/ui/` can make these two tests pass; the other 17 acceptance tests in the mapped set pass, and `test_ui_live.py` passes (17). The acceptance files cannot be changed by a builder. No code changed this round. A human decides: fix or pin the httpx2/starlette test-client pair, or let the tester change those two calls to `data={"flow": [...]}`.

## Ask: tester

Two acceptance tests cannot run on the pinned client, whatever the app does:
`test_story_4_run_several_flows_and_watch_them_live.py::test_post_runs_queues_one_run_per_flow_and_redirects_to_live` (line 41) and
`::test_db_smoke_and_noop_smoke_together_arrive_over_the_stream_and_pass` (line 252) post
`data=[("flow", "db_smoke"), ("flow", "noop_smoke")]`. The same form appears in
`test_interfaces.py` lines 139 and 153 (not in this ticket's Acceptance line).

Repro, no app code involved (starlette 1.7.0 TestClient over httpx2 2.13.1, the pins in commands.md Setup):

    app = Starlette(routes=[Route("/", h, methods=["POST"])])   # h awaits request.body()
    TestClient(app).post("/", data={"flow": ["a", "b"]})            # works: body "flow=a&flow=b"
    TestClient(app).post("/", data=[("flow","a"),("flow","b")])     # TypeError: sequence item 0: expected a bytes-like object, tuple found

The TypeError is raised in `httpx2/_models.py` `read()` before the app sees a byte. spec.md asks for a repeated
`flow` form field, which `data={"flow": [...]}` sends identically on the wire (`flow=a&flow=b`), and the app's
own 17 tests use that form. Question: change those calls (and the two in test_interfaces.py) to
`data={"flow": ["db_smoke", "noop_smoke"]}`, or give another way the pinned client can send a repeated field.
Dependency pins are outside this ticket. Everything else in the Acceptance line passes (16 of 18 in the story 4 file; the story 2 toggle test passes).

## Consulted (tester)

**Question:**

Two acceptance tests cannot run on the pinned client, whatever the app does:
`test_story_4_run_several_flows_and_watch_them_live.py::test_post_runs_queues_one_run_per_flow_and_redirects_to_live` (line 41) and
`::test_db_smoke_and_noop_smoke_together_arrive_over_the_stream_and_pass` (line 252) post
`data=[("flow", "db_smoke"), ("flow", "noop_smoke")]`. The same form appears in
`test_interfaces.py` lines 139 and 153 (not in this ticket's Acceptance line).

Repro, no app code involved (starlette 1.7.0 TestClient over httpx2 2.13.1, the pins in commands.md Setup):

    app = Starlette(routes=[Route("/", h, methods=["POST"])])   # h awaits request.body()
    TestClient(app).post("/", data={"flow": ["a", "b"]})            # works: body "flow=a&flow=b"
    TestClient(app).post("/", data=[("flow","a"),("flow","b")])     # TypeError: sequence item 0: expected a bytes-like object, tuple found

The TypeError is raised in `httpx2/_models.py` `read()` before the app sees a byte. spec.md asks for a repeated
`flow` form field, which `data={"flow": [...]}` sends identically on the wire (`flow=a&flow=b`), and the app's
own 17 tests use that form. Question: change those calls (and the two in test_interfaces.py) to
`data={"flow": ["db_smoke", "noop_smoke"]}`, or give another way the pinned client can send a repeated field.
Dependency pins are outside this ticket. Everything else in the Acceptance line passes (16 of 18 in the story 4 file; the story 2 toggle test passes).

**Answer:**

Change the calls to the dict-of-list form: `data={"flow": ["db_smoke", "noop_smoke"]}`. Do this at story 4 lines 41 and 252. These are acceptance files, so the tester makes the edit; the builder does not (tasks/08 line 134 says the builder cannot change them). Ticket 08 needs no app change for these two tests and no change to the pins.

Make the same change everywhere the tuple-list form appears in `test_interfaces.py`, not only at lines 139 and 153:
- 139 and 153: `data={"flow": [f"flow_{i:02d}" for i in range(20)]}` (with `flow_9{i:02d}` at 153).
- 150: `names = {"flow": [f"flow_{batch}{i:02d}" for i in range(20)]}`. The question left this one out, and it fails the same way.
- 126–127, also left out: the 400 test loops over `[("flow","db_smoke"),("flow","a/b")]`, `[("flow","../x")]`, `[]` and a 21-tuple list. Rewrite them as `{"flow": ["db_smoke","a/b"]}`, `{"flow": ["../x"]}`, `{}` and `{"flow": [...21 names]}`.

These test_interfaces edits fall outside ticket 08's Acceptance line. Ticket 07/08's interface tests still depend on them, so one tester edit should fix them all.

If the tester wants to keep the spelling "a list of pairs", there is another way that also works on the pins. Pre-encode the body with `content=urllib.parse.urlencode(pairs)` and `headers={"content-type": "application/x-www-form-urlencoded", "Origin": S.ORIGIN}`. It sends the same bytes, but it is noisier and has to merge with the `POST` headers dict. I recommend the dict-of-list form.

## Ask: po

Re-run now: the Acceptance line gives 2 failed, 17 passed. The only failures are the test-side calls, and the tester has answered (`## Consulted (tester)`): the fix is a change to the acceptance calls, which a builder may not make. Ruling needed: TEST WRONG or CODE WRONG.

Tests: `plans/stepper-ui/acceptance/test_story_4_run_several_flows_and_watch_them_live.py::test_post_runs_queues_one_run_per_flow_and_redirects_to_live` (line 41) and `::test_db_smoke_and_noop_smoke_together_arrive_over_the_stream_and_pass` (line 252). Both post `data=[("flow", "db_smoke"), ("flow", "noop_smoke")]`.

Spec lines: spec.md 119 ("`POST /runs` with one or more `flow` fields queues one run per flow and redirects to ...") and spec.md 347 (`POST /runs` (form, `flow` repeated) | 303 to `/live`; 400 bad name; 429 queue full). Both ask for a repeated `flow` form field. Neither says the client must send it as a list of tuples.

Evidence: the pinned client (starlette 1.7.0 TestClient over httpx2 2.13.1) raises `TypeError: sequence item 0: expected a bytes-like object, tuple found` in `httpx2/_models.py` `read()` before any app code runs. `data={"flow": ["a", "b"]}` sends the same bytes (`flow=a&flow=b`) and works; the app's own 17 tests use it, and the other 17 acceptance tests pass.

Tester's answer: change the calls to the dict-of-list form `data={"flow": ["db_smoke", "noop_smoke"]}` at story 4 lines 41 and 252. The same tuple-list form also appears in `test_interfaces.py` (lines 126-127, 139, 150, 153), outside this ticket's Acceptance line. No app change and no pin change is needed. Alternative: pre-encode with `content=urllib.parse.urlencode(pairs)` plus the form content-type header.

My view: TEST WRONG. The code follows the spec; a TEST WRONG ruling sends the fix to the tester. No code changed this round.

## Consulted (po)

**Question:**

Re-run now: the Acceptance line gives 2 failed, 17 passed. The only failures are the test-side calls, and the tester has answered (`## Consulted (tester)`): the fix is a change to the acceptance calls, which a builder may not make. Ruling needed: TEST WRONG or CODE WRONG.

Tests: `plans/stepper-ui/acceptance/test_story_4_run_several_flows_and_watch_them_live.py::test_post_runs_queues_one_run_per_flow_and_redirects_to_live` (line 41) and `::test_db_smoke_and_noop_smoke_together_arrive_over_the_stream_and_pass` (line 252). Both post `data=[("flow", "db_smoke"), ("flow", "noop_smoke")]`.

Spec lines: spec.md 119 ("`POST /runs` with one or more `flow` fields queues one run per flow and redirects to ...") and spec.md 347 (`POST /runs` (form, `flow` repeated) | 303 to `/live`; 400 bad name; 429 queue full). Both ask for a repeated `flow` form field. Neither says the client must send it as a list of tuples.

Evidence: the pinned client (starlette 1.7.0 TestClient over httpx2 2.13.1) raises `TypeError: sequence item 0: expected a bytes-like object, tuple found` in `httpx2/_models.py` `read()` before any app code runs. `data={"flow": ["a", "b"]}` sends the same bytes (`flow=a&flow=b`) and works; the app's own 17 tests use it, and the other 17 acceptance tests pass.

Tester's answer: change the calls to the dict-of-list form `data={"flow": ["db_smoke", "noop_smoke"]}` at story 4 lines 41 and 252. The same tuple-list form also appears in `test_interfaces.py` (lines 126-127, 139, 150, 153), outside this ticket's Acceptance line. No app change and no pin change is needed. Alternative: pre-encode with `content=urllib.parse.urlencode(pairs)` plus the form content-type header.

My view: TEST WRONG. The code follows the spec; a TEST WRONG ruling sends the fix to the tester. No code changed this round.

**Answer:**

Ruled by spec.md 347: "`POST /runs` (form, `flow` repeated) | 303 to `/live`; 400 bad name; 429 queue full", and spec.md 119: "`POST /runs` with one or more `flow` fields queues one run per flow and redirects to `/live`."

The spec asks for a form body with the `flow` field repeated. It does not say how the client builds that body. The failing calls never reach the app: the pinned TestClient rejects `data=[(...), (...)]` before it sends anything. `data={"flow": [...]}` sends exactly the body the spec describes (`flow=a&flow=b`). The code must not change. The tester should rewrite the calls at story 4 lines 41 and 252 as `data={"flow": ["db_smoke", "noop_smoke"]}`. The tester should fix the same tuple-list form in `test_interfaces.py` at lines 126-127, 139, 150 and 153 in the same change, or those tests will fail the same way next. Keep each test's intent: the empty list at line 126 should become `{}` or `{"flow": []}`, which sends no `flow` field, so the 400 case still runs. The builder changes nothing.

The product owner ruled the test wrong: leave it failing and finish the rest. The tester changes it once this ticket is resolved.

## Answer (round 3)

No code changed. The po ruled the two acceptance calls TEST WRONG (`## Consulted (po)`), so `test_post_runs_queues_one_run_per_flow_and_redirects_to_live` and `test_db_smoke_and_noop_smoke_together_arrive_over_the_stream_and_pass` stay failing until the tester changes their `data=[(...)]` calls to `data={"flow": [...]}`. Re-run now: the Acceptance line gives 2 failed, 17 passed; `test_ui_live.py` 17 passed; `pyrepnix --no-color check` 0 new.
