# stepper-ui — Spec

## Problem

Everything Stepper knows about its flows and runs is reachable today only from the CLI
(`stepper list`, `stepper runs`, `stepper run`) or over MCP. To see which flows exist,
whether they are valid and ready on this machine, why the last run failed and what its
screenshots show, the user has to type commands and open JSON and PNG files by hand. A run
started from the CLI blocks the terminal, two runs mean two terminals, and nothing shows a
run's steps while it is still going: `reports/<run_id>/results.json` is written only when the
run ends, so a run that crashed or was killed shows no steps at all.

The user wants to open Stepper like an app, with one click, see the flows, reports and
screenshots on a page, start one or several runs from there and watch their steps arrive.

## Goal and the bar

`stepper ui` serves a local web page (Flows, Reports, Run report, Live run) on 127.0.0.1,
guarded by a per-launch token. Runs started there go through a queue (3 at a time by
default), each one a `stepper run` subprocess, and their steps stream live. `stepper ui
--install-launcher` installs a "Stepper" app with icon B that starts the server in the
background when none is running and opens it in the browser. The engine writes one JSON
line per finished step to `reports/<run_id>/progress.jsonl`, and `read_run` falls back to it.

**The bar.** `pytest stepper/tests/unit/` passes, including new tests that
(a) build the app with Starlette's TestClient against a temp project holding a finished
`db_smoke` run and check every page returns 200 with the token and is refused without it or
with a foreign Host; (b) start `db_smoke` and `noop_smoke` together through the run queue
and see both runs' steps arrive over the live stream to the end; (c) build the launcher into
a temp folder and check its files. And `pyrepnix check` shows no new lint or code-security
findings: it exits 0 and prints `0 new`. Every severity counts, bandit LOW included
(§ Decisions, "Every severity counts").

On this host the plain `pytest stepper/tests/unit/` also fails one case that has nothing to
do with this feature: `test_doc_paths_exist.py` reads the untracked, git-excluded
`.claude/skills/feature-flow/SKILL.md` that the feature-flow install put there. The plan's
Test command deselects that one case (see commands.md); CI has no such file.

## Stories

### Story 1: Live steps survive an unfinished run

**As a** user reading a run, **I want** a run's finished steps to be on disk as they finish,
**so that** a run that is still going, crashed or was stopped still shows its steps.

- [ ] While a run is going, each finished top-level step adds one JSON line to
      `reports/<run_id>/progress.jsonl`, with the same keys as that step's row in
      `results.json` (`num`, `description`, `action`, `status`, `duration_ms`,
      `screenshots`, `error`, ...).
- [ ] `agent_api.read_run(run_id)` on a run folder with `progress.jsonl` and no
      `results.json` returns those steps, with status `incomplete` and the step counts
      taken from them; a truncated last line is ignored, not an error.
- [ ] `agent_api.list_runs()` counts the same steps for such a run.
- [ ] A finished run's `read_run` answer is unchanged (it still reads `results.json`).
- [ ] A run refused before its first step still leaves no run folder, even when
      `launch.json` was written; a folder holding anything besides `launch.json` (a step
      line, a screenshot, a log) is never removed by that clean-up.

### Story 2: Browse flows and reports

**As a** user, **I want** to see my flows and past runs on a page, **so that** I do not need
the CLI to know what exists and why a run failed.

- [ ] `GET /flows` lists every workflow grouped by component, with its domains, valid/ready
      state, last run, a Run button and a checkbox per row with a "Run selected" button.
- [ ] `GET /reports` lists runs newest first; `?status=failed` and `?flow=db_smoke` narrow it.
- [ ] `GET /runs/<run_id>` shows summary tiles, a failure callout with the failed step's
      screenshot, the steps table, a screenshot gallery that opens in a lightbox, and the
      log tail.
- [ ] `GET /runs/<run_id>/screenshots/<name>.png` returns the PNG; a name with a path in it
      or an unknown run answers 404 with the error page.
- [ ] With no runs, Reports shows an empty state; Flows shows "Never run" for each flow.
- [ ] With no project folder, Flows and Reports answer 200 with an empty state that
      contains `stepper init`. "No project folder" is what `agent_api.list_runs()` answers
      with an `error` for: `STEPPER_HOME` unset, no `stepper.toml` in the current folder or
      above it, and not a source checkout. A test makes it with
      `monkeypatch.delenv("STEPPER_HOME", raising=False)`, `monkeypatch.chdir(tmp_path)` and
      `monkeypatch.setattr(stepper.bootstrap.project, "is_source_checkout", lambda: False)`,
      then builds the app with `stepper_root=None`.
- [ ] The page follows the original mockups: dark `#18181B` sidebar, light `#F6F6F4`
      content, `#2453D6` accent, Inter/system font, mono for names. What a test can read:
      - every page has `<button id="theme-toggle">` and `<button id="sidebar-toggle"
        aria-expanded="true">` in the sidebar, and loads `/static/app.css` and
        `/static/shell.js`;
      - `/static/app.css` contains `#18181B`, `#F6F6F4` and `#2453D6` (any case), a
        `@media (prefers-color-scheme: dark)` block, `[data-theme="dark"]` and
        `[data-theme="light"]` rules, a `.sidebar-collapsed` rule (the icon rail) and a
        `@media (max-width: 760px)` block (the top bar);
      - `/static/shell.js` contains the `localStorage` keys `stepper.theme` (`light` or
        `dark`; unset means follow `prefers-color-scheme`) and `stepper.sidebar`
        (`collapsed` or `expanded`), sets `data-theme` on `<html>` and toggles the class
        `sidebar-collapsed` on `<html>`.
      That the toggles work in a browser is the reviewer's to judge.
- [ ] No request leaves the machine: no page or stylesheet has a `src=`, `href=`, `url(` or
      `@import` pointing at `http://` or `https://`, no inline `<script>` body and no
      `on*=` attribute.

### Story 3: Only the person who launched it gets in

**As** the user, **I want** the UI to refuse anything but my own browser, **so that** a web
page or another process cannot start runs (which can run scripts on my Mac or my database).

- [ ] The server listens on 127.0.0.1 only.
- [ ] A request with no `stepper_ui` cookie holding the launch token is refused with 403,
      on every route, static files included.
- [ ] A request whose `Host` is not `127.0.0.1:<port>` or `localhost:<port>` is refused
      with 400, even with the token.
- [ ] A POST whose `Origin` is missing or is not `http://127.0.0.1:<port>` /
      `http://localhost:<port>` is refused with 403, even with the token.
- [ ] `GET /?code=<one-time code>` sets the cookie (HttpOnly, SameSite=Strict, Path=/) and
      redirects (303) to the same path without the code; the same code a second time, an
      expired code (older than 120 s) or a made-up one is refused with 403.

### Story 4: Run several flows and watch them live

**As a** user, **I want** to start one or several runs from the page and watch their steps,
**so that** I can run flows without a terminal and see where each one is.

- [ ] `POST /runs` with one or more `flow` fields queues one run per flow and redirects to
      `/live`. At most `--max-parallel` (default 3) run at once; the rest wait as `queued`.
- [ ] `GET /live` shows every queued, running and recently finished run, each as a
      `<section data-job="<job_id>" data-state="<job state>">` with a Stop form for a queued
      or running job, its latest screenshot and its log. Its steps are an `<ol>` of
      `<li data-step="<num>" data-state="...">`, one per top-level step of the flow (from
      `agent_api.read_flow`): a step with a row in `read_run` has that row's status
      (`passed`, `failed`, `skipped`, `healed`); in a running job the first step without a
      row is `running`; every other step without a row is `waiting`. A test reaches this by
      passing `create_app` a queue whose `snapshot()` names a running job and a run folder
      holding one line of `progress.jsonl` for a three-step flow: step 1 `passed`, step 2
      `running`, step 3 `waiting`. `/static/live.js` moves the same `data-state` values on
      each stream event (the reviewer judges it in a browser).
- [ ] `GET /live/stream` is a `text/event-stream` that sends the current state first, then
      every new step, and ends with an `end` event once no run is queued or running.
- [ ] `POST /jobs/<job_id>/stop` stops a running run (its process and children: the
      process group on POSIX, `taskkill /t` on Windows) or drops a queued one; the run shows as `stopped`, and its report keeps the steps that finished.
- [ ] Starting `db_smoke` and `noop_smoke` together, both runs' steps arrive over the stream,
      each run ends `passed`, and the stream ends.

### Story 5: Open Stepper like an app

**As a** user, **I want** a "Stepper" app with its own icon, **so that** one click opens the UI.

- [ ] `stepper ui` starts the server in the foreground and opens the browser.
- [ ] `stepper ui --open` reuses a running server found through the state file in the user's
      config dir, or starts one in the background, then opens the browser; `stepper ui --stop`
      stops it; the sidebar's Quit button stops it too.
- [ ] `stepper ui --install-launcher` installs `~/Applications/Stepper.app` (macOS), a
      `stepper.desktop` entry (Linux) or a Start Menu `Stepper.lnk` (Windows), each with
      icon B, each running `<python> -m stepper ui --open` in the project folder;
      `--uninstall-launcher` removes what was installed.
- [ ] Building the launcher for each platform into a temp folder produces the expected files:
      a macOS bundle with `Info.plist` and an executable `Contents/MacOS/Stepper`, a
      `.desktop` file with a correctly quoted `Exec`, and a Windows shortcut script naming
      `pythonw.exe` and the `.ico`.

## Scope

In:
- `stepper/ui/` (new package): app, security, run queue, server/state file, launcher,
  templates, static files, icons. An optional `ui` extra in pyproject.toml.
- In `stepper/agent_api.py`: a non-blocking `start_run` and `find_run`; the `progress.jsonl`
  fallback in `read_run` / `list_runs`.
- In `stepper/engine/reporter/run_report_reporter.py`: `progress.jsonl` and `launch.json`.
- `stepper ui` in `stepper/cli.py`.
- pyrepnix as a gate check: `[tool.pyrepnix]`, `[tool.ruff]`, `[tool.bandit]`, a `lint`
  extra and `.pyrepnix-baseline.json`.
- Docs: `docs/ui.md`, CLAUDE.md run commands and tree, README.

Not in scope:
- Flow editor, Blocks page, "Ask Claude to build a flow", Allure link: not planned.
- Schedules: the next feature, `stepper-ui-schedules`.
- Hosting, multi-user, remote access, React: not planned.
- Per-run variables or env from the page: the Run button runs the saved flow as is. A flow
  that needs a base URL shows "Not ready" (from `list_flows`), as `validate` does.
- A flow detail page: a flow's name links to Reports filtered by that flow.

## Happy path

1. User double-clicks "Stepper" → the launcher runs `python -m stepper ui --open` in the
   project folder → no server is running, so one starts detached and writes the state
   file → the browser opens `http://127.0.0.1:<port>/?code=<code>` → the server sets the
   cookie and redirects to `/flows`.
2. User ticks `db_smoke` and `noop_smoke`, presses "Run selected" → `POST /runs` queues both
   → redirect to `/live` → both start (max 3) → each step ticks to passed as its line lands
   in `progress.jsonl` → both end passed → the stream sends `end`.
3. User opens Reports → sees both runs at the top → opens one → tiles, steps, screenshots.
4. User presses Quit → server stops every running run, removes the state file and exits →
   the page says Stepper has stopped.

## Edge cases

| Trigger | Expected behaviour | Handled in ticket |
|---|---|---|
| A run is killed or crashes before `results.json` | `read_run` shows the steps from `progress.jsonl`, status `incomplete` | 02 |
| Last line of `progress.jsonl` half written | That line is skipped | 02 |
| The same flow started twice at once | Each job finds its own run folder by its launch tag, never the other's | 03, 07 |
| The flow is refused before it starts (invalid, domain not ready) | Job ends `not_started` with the child's last output lines | 07 |
| More than 50 jobs queued | `POST /runs` answers 429 and queues nothing | 07, 08 |
| A name with `/` (or no name, or more than 20) in `POST /runs` | 400, nothing queued | 07, 08 |
| A well-formed name with no such workflow | Queued, then `not_started` with "no workflow named" | 07 |
| Stop on a queued job | Dropped, shown as `stopped`, never started | 07 |
| Stop on a finished or unknown job | 404, nothing else happens | 08 |
| Quit with runs going | The Quit form asks to confirm; the runs are stopped first | 05, 09 |
| `EventSource` reconnects after `end` | The page closes the stream on `end`; a reconnect gets the full state again | 08 |
| `stepper ui` while one is already running | Refuses and prints the URL hint `stepper ui --open` | 09 |
| State file left by a server that died | `--open` sees the health check fail, deletes it and starts a new one | 09 |
| `--max-parallel 0` or 20 | Refused: must be 1 to 8 | 09 |
| No project folder (installed Stepper) | Empty state on Flows and Reports naming `stepper init` | 05 |
| No runs yet | Reports empty state; Flows "Never run" | 05 |
| Unknown run id, bad screenshot name | 404 error page | 06 |
| `iconutil` / `sips` missing (not macOS) | The `.app` is built without `.icns` and a note is printed | 10 |
| Launcher installed twice | Overwrites its own files, nothing else | 10 |

## Design

```
 browser ──GET/POST + cookie──► LocalOnly (security.py)
                                   │ host, token, origin ok
                                   ▼
                              Starlette app (app.py)
             read pages ──► agent_api.list_flows / list_runs / read_run / screenshot
             POST /runs ──► RunQueue (runs.py) ──start_run──► `python -m stepper run X`
                                   │ tick: poll, find_run(tag)         │
                                   ▼                                   ▼
             /live/stream ◄── read_run(run_id) ◄── reports/<id>/progress.jsonl
                                                     (record_step, one line per step)
 stepper ui --open ──state file──► running server? ─no─► start detached, then open browser
 failure path: refused request ──► 400/403, nothing reached; run refused ──► job not_started
```

- **Engine.** `RunReportReporter.record_step` appends the step's row to `progress.jsonl` and
  flushes. `open()` writes `launch.json` (`{"tag": ...}`) when the environment holds
  `STEPPER_RUN_TAG`, so the process that started the run can find its folder.
- **agent_api.** `run_flow` and the new `start_run` build the child command and environment
  with one shared helper. `start_run` returns at once with the `Popen`; `find_run(name, tag)`
  answers the run folder whose `launch.json` holds the tag.
- **UI.** A pure-ASGI middleware does host, token, code and origin checks before any route.
  Pages are Jinja2 templates over a base shell; the CSS is the original mockups' look with
  the designer's components; JS is plain files (theme, sidebar, lightbox, live). The queue
  lives in the server process and is ticked by a background task started in the app's
  lifespan. The stream reads only through `read_run`.
- **CLI and launcher.** `stepper ui` binds a socket on 127.0.0.1 and hands it to uvicorn,
  writes the state file (0600) and removes it on exit. The launcher runs `stepper ui --open`
  with the project folder as working directory, so the existing `stepper.toml` lookup finds
  the project.

### Decisions

- **Starlette, not FastAPI** — options: Starlette + Jinja2, FastAPI. Chosen: Starlette. Why:
  starlette and uvicorn already come with the `mcp` extra; FastAPI adds pydantic routing the
  UI does not need. Correction to the brief's assumption: Jinja2 does **not** come with
  `mcp`; the `ui` extra adds it (pure Python, with MarkupSafe).
- **Plain JS + `EventSource`, no htmx** — options: plain JS, htmx. Chosen: plain JS. Why: the
  pages are server-rendered GET/POST forms; only the live page and the lightbox need script.
- **SSE with Starlette's `StreamingResponse`, not sse-starlette** — options: StreamingResponse
  writing `event:`/`data:` lines, sse-starlette's `EventSourceResponse`. Chosen:
  StreamingResponse. Why: no dependency for ten lines of framing.
- **How a started run finds its folder** — options: (A) pass a random tag in
  `STEPPER_RUN_TAG` and have the reporter write it to `launch.json`; (B) diff the reports
  folder by flow name and never start a second run of the same flow until the first one's
  folder appears. Chosen: A. Why: B guesses by timing and swaps two runs of the same flow,
  which would make Stop kill the wrong process.
- **Token in the URL** — options: (A) a one-time code in the URL, exchanged for the launch
  token in the cookie, minted by the server for the foreground start and by `--open`
  through an authenticated `POST /api/open-code`; (B) the launch token itself in the URL,
  accepted every time. Chosen: A. Why: the brief says the token is accepted once in the
  URL, and a URL travels through process arguments (`xdg-open`, `open`) that other local
  users can read and through browser history; a used code is worthless.
- **One server per user** — options: one per user (one state file), one per project.
  Chosen: one per user. Why: the launcher is one icon; `--open` from another project says
  which project the running server serves, and `--stop` then `--open` switches.
- **Lint rules** — options: (A) ruff `select = ["E9", "F"]` (syntax errors and pyflakes; 24
  existing findings); (B) ruff's default rule set (726 existing findings). Chosen: A. Why:
  pyrepnix fingerprints a finding by file, line and column, so any edit above a baselined
  finding makes it "new". With B nearly every file a ticket edits would fail the gate on
  findings it did not write. Measured on a copy of this repo: after `--write-baseline`,
  inserting one line at the top of `stepper/agent_api.py` turned 5 baselined findings
  into new ones (exit 1).
- **Every severity counts** — options: (A) `severity-threshold = "info"`: the gate fails on
  any new finding, bandit LOW included, so its exit code and its printed `N new` always
  agree, and a LOW finding this feature means to have (`import subprocess`, a `Popen` of
  our own CLI, `taskkill`, `sips`, `iconutil`, `powershell`) carries
  `# nosec <id> - <reason>` on its line; (B) the default `"warning"`: LOW findings never
  fail the gate, but `pyrepnix check` still prints them as new, so the bar's "shows no new
  findings" would read false on a green gate. Chosen: A. Why: the brief's bar says the
  check *shows* no new findings, and each subprocess call in this feature is exactly the
  kind of line a code-security check should make someone look at; the reason on the
  `# nosec` line is what the reviewer reads. Measured cost (map.md): ticket 02 has to mark
  the two LOW findings in `stepper/agent_api.py` that its edit moves.
- **Bandit skips B101** (assert) — options: skip it, or keep it. Chosen: skip. Why: with
  every severity counting, each `assert` in a new pytest test would be a new finding, and
  the baseline would hold 2781 of them; skipping it leaves 147 entries.
- **The 1024 PNG and the .ico are built once and committed** — options: commit
  `icon-1024.png` and `stepper.ico` rendered from `icon-b.svg`; render at install time.
  Chosen: commit. Why: no SVG renderer is installed (ImageMagick here has no SVG
  delegate, and there is no cairosvg), and an install must not need a browser. Playwright
  (already a dependency) renders it once with `screenshot(omit_background=True)` (map.md),
  Pillow writes the `.ico`, and the `.icns` is made on macOS at install time with
  `sips`/`iconutil`.
- **The launcher passes the project folder as the working directory**, not as a new flag.
  Why: `find_project()` already walks up from cwd to `stepper.toml`.
- **New UI tests go in new test files.** Why: `test_run_tools.py` and
  `test_run_report_reporter.py` hold baselined bandit findings (B108) whose lines would move.
- **Stories.** 01 (the gate's config) stands alone: it is not engine work. 02 and 03 also
  stand alone: both are level 3 (02 changes what `discard()` deletes, 03 starts processes)
  and a level 3 ticket is built alone in any story, and two tickets are too few for one.
  `pages` (04–06): strict, it carries the auth middleware. `runs` (07–09): strict, it
  starts and kills processes and writes the token to disk.

## Interfaces

**Run folder files** (written by the engine):
- `reports/<run_id>/progress.jsonl`: one JSON object per line, per finished top-level step,
  same keys as a `results.json` step row: `num`, `description`, `action`, `status`,
  optional `domain`, `confidence`, `duration_ms`, `screenshots` (file names), `error`,
  `skip_reason`, `output`, optional `heal_attempts`.
- `reports/<run_id>/launch.json`: `{"tag": "<32 hex>"}`, only when the run was started with
  `STEPPER_RUN_TAG` set to 32 lowercase hex characters; any other value is ignored.

**`stepper/agent_api.py`**
- `start_run(name, variables=None, *, heal=0, viewport=None, show=False, heal_cache=True,
  env=None, allow_domains=None, stepper_root=None) -> dict` — validates like `run_flow`
  and returns at once: `{"started": True, "flow": name, "tag": str, "process":
  subprocess.Popen, "output_path": str}` or `{"started": False, "error": str, ...}`. The
  child's stdout and stderr go to the file at `output_path`, never a pipe. On POSIX the
  child leads a new session; on Windows a new process group.
- `find_run(name, tag, *, stepper_root=None) -> str | None` — the run id whose folder is
  labelled `name` and whose `launch.json` holds `tag`.
- `read_run` / `list_runs`: unchanged signatures; the `progress.jsonl` fallback above.

**`stepper/ui/app.py`**: `create_app(*, port: int, token: str, queue=None,
stepper_root=None, on_quit=None) -> starlette.applications.Starlette`. Without `queue` it
makes a `RunQueue(stepper_root=stepper_root)`; any object with the same `submit`, `stop`,
`tick`, `snapshot`, `active` and `shutdown` will do (tests pass fakes). A test reaches it with
`TestClient(app, base_url=f"http://127.0.0.1:{port}")` and
`client.cookies.set("stepper_ui", token)`.

| Route | Answer |
|---|---|
| `GET /` | 303 to `/flows` (after a `?code=` exchange, to the same path without it) |
| `GET /flows` | Flows page |
| `GET /reports?status=&flow=` | Reports page |
| `GET /runs/{run_id}` | Run report page; 404 page for an unknown or malformed id |
| `GET /runs/{run_id}/screenshots/{name}` | `image/png`; 404 otherwise |
| `GET /live` | Live run page |
| `GET /live/stream` | `text/event-stream`; events `state`, `step`, `job`, `log`, `end` |
| `POST /runs` (form, `flow` repeated) | 303 to `/live`; 400 bad name; 429 queue full |
| `POST /jobs/{job_id}/stop` | 303 to `/live`; 404 unknown or finished job |
| `POST /quit` | stops runs, answers a "Stepper has stopped" page, then exits |
| `GET /api/health` | `{"ok": true, "pid": int, "project": str or null}` |
| `POST /api/open-code` | `{"url": "http://127.0.0.1:<port>/?code=<code>"}` |
| `GET /static/...` | CSS, JS, icons |

Every response carries `Content-Security-Policy: default-src 'self'; img-src 'self';
style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'; base-uri
'none'; form-action 'self'`, `X-Content-Type-Options: nosniff` and `Referrer-Policy:
no-referrer`.

**Stream events** (`event:` name, `data:` JSON): `state` — `{"jobs": [job, ...]}` with every
step so far; `job` — one job's new state; `step` — `{"job_id", "run_id", "step": <row>}`;
`log` — `{"job_id", "lines": [...]}`; `end` — `{}`, then the stream closes. A job (as the
stream and the Live page see it) is `{"job_id", "flow", "state", "run_id": str|null,
"total_steps": int, "steps": [...], "latest_screenshot": str|null, "error": str|null}`,
where `state` is `queued`, `running`, `stopped`, `not_started`, or once its process ended
the run's `read_run` status (`passed`, `failed`, `healed`, `empty`, `incomplete`).

**`stepper/ui/security.py`**: `LocalOnly(app, *, port, token, codes)` (pure ASGI);
`CodeBook(ttl_s=120)` with `mint() -> str` and `redeem(code) -> bool` (single use).
Cookie name `stepper_ui`.

**`stepper/ui/runs.py`**: `RunQueue(max_parallel=3, *, stepper_root=None, start=None,
find=None, max_queued=50)` (`start`/`find` default to `agent_api.start_run` /
`find_run`); `submit(names: list[str]) -> list[dict]` (raises `ValueError` for a malformed name,
`QueueFull` past `max_queued`; either way nothing is queued), `stop(job_id) -> bool`,
`tick() -> None`, `snapshot() -> list[dict]` (each `{"job_id", "flow", "state", "run_id",
"error"}`), `active() -> bool`, `shutdown()`.

**`stepper/ui/server.py`**: `state_dir() -> Path` (`$XDG_CONFIG_HOME/stepper` or
`~/.config/stepper`; `~/Library/Application Support/Stepper`; `%APPDATA%\Stepper`),
`read_state(dir=None) -> dict | None`, `serve(*, port=0, max_parallel=3,
open_browser=True, state_dir=None) -> int`, `open_ui(*, state_dir=None) -> int`,
`stop_ui(*, state_dir=None) -> int`. State file `ui.json`: `{"pid", "port", "token",
"project", "started_at"}`, mode 0600.

**`stepper/ui/launcher.py`**: `build_launcher(system: "Darwin"|"Linux"|"Windows", dest:
Path, *, python: str, workdir: Path) -> list[Path]` (writes files only, runs nothing);
`install_launcher() -> int`, `uninstall_launcher() -> int`.

**CLI**: `stepper ui [--port N] [--max-parallel N] [--no-browser] [--open | --stop |
--install-launcher | --uninstall-launcher]`.

## Migration and compatibility

- Old run folders have no `progress.jsonl`; `read_run` reads them as before.
- `run_flow`'s answer is unchanged; it now shares the command builder with `start_run`.
- New run folders gain `progress.jsonl` (and `launch.json` when started by the UI).
- New dependencies only in the optional `ui` and `lint` extras; `requirements.txt` gains the
  pins CI needs to collect the UI tests (`starlette`, `Jinja2`, `uvicorn`, `httpx2`).

## Risks

- Runs execute code (mac and db domains); the UI is a way to start them — every route is
  behind `LocalOnly`; tickets 01 (the gate's baseline), 02 (what `discard()` deletes), 03,
  04, 07, 08, 09 and 10 (writes and deletes in the home folder) are level 3.
- pyrepnix fingerprints by line: an edit above a baselined finding fails the gate — the
  lint rule set is narrow, ticket 02 removes the three unused imports in `run_flow` and
  marks the two LOW subprocess findings its edit moves, and new tests go in new files.
- Killing a run can leave a browser behind — the child leads its own session / process
  group and Stop kills the group.
- `EventSource` reconnects forever — the page closes it on `end`; each connect gets the full
  state, so a reconnect never loses steps.
- Only file contents of the launchers are testable on Linux — `build_launcher` writes files
  and runs nothing, so all three platforms are checked here; `install_launcher` is the only
  part that runs `iconutil`/PowerShell.

## UI

The look follows the original mockups, copied into this plan for reference:
`plans/stepper-ui/design/mockups/` (Flows, Reports, Run_report, Live_run, sd_happy_path).
The designer's components, tokens and accessibility notes may be reused from
`plans/stepper-ui/design/DESIGN.md` and `plans/stepper-ui/design/styles.css`, and the empty
and error states from `plans/stepper-ui/design/empty.html`, but colours and layout follow the
mockups. The mockups load Inter from Google Fonts; the app must not: its font stack is
`Inter, system-ui, -apple-system, "Segoe UI", sans-serif`, Inter used only when installed.

```
┌──────────┬─────────────────────────────────────────────────────┐
│ ▣ Stepper│ Flows                                  [Run selected]│
│          │ ┌─────────────────────────────────────────────────┐ │
│ Flows    │ │☐ name        domains   state      last run  Run │ │
│ Reports  │ │ db ─────────────────────────────────────────── 2 │ │
│ Live (2) │ │☐ db_smoke    db        Valid      ✓ 2m ago  [▶] │ │
│          │ │☐ db_web_mixed db web   Not ready  Never run [▶] │ │
│          │ └─────────────────────────────────────────────────┘ │
│ ● 127.0.0.1:8765 │                                             │
│ [◐ theme] [«]    │                                             │
│ [Quit]   │                                                     │
└──────────┴─────────────────────────────────────────────────────┘
 sidebar #18181B, content #F6F6F4, accent #2453D6; « collapses to an icon rail
```

States per page: loading is not needed (server-rendered); empty (no runs / no project);
error (404/500 page with a link back to Flows); refused (403/400 plain page, no app data).
