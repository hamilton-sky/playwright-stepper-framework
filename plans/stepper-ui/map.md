# Map: stepper-ui

## Destination

`stepper ui` serves a local page on 127.0.0.1, behind a per-launch token, to browse flows,
read run reports (tiles, steps, screenshots, log) and start one or several runs through a
queue (3 at a time by default) whose steps stream live. `stepper ui --open`, `--stop` and a
Quit button manage a background server found through a state file; `--install-launcher`
installs a "Stepper" app with icon B on macOS, Linux and Windows. The engine writes
`reports/<run_id>/progress.jsonl`, and `read_run` falls back to it. pyrepnix (ruff + bandit,
with a baseline) is a gate check.

**The bar.** `python3 -m pytest stepper/tests/unit/ -q` passes (on this host with the one
deselect in commands.md's Test line), including the new tests (a) pages with/without the
token and with a foreign Host, (b) `db_smoke` + `noop_smoke` through the queue and the live
stream, (c) the launcher built into a temp folder; and `pyrepnix check` exits 0 printing
`0 new` (with `severity-threshold = "info"` the two always agree: every new finding, bandit
LOW included, counts). Ticket 12 runs both.

## How to work this

- See what is ready: `python3 scripts/flow-status.py stepper-ui`. Take the lowest numbered READY ticket.
- Claim: set `Status: claimed` in the ticket and save before starting.
- Resolve: write the result under `## Answer`, set `Status: resolved`, then add one line to
  Decisions so far below.
- See the graph: `python3 scripts/flow-status.py stepper-ui --mermaid` (coloured by status, drawn on demand).
- Commands live in `commands.md` (frozen). Lessons live in `learnings.md` (append only).
- Status lives only in the ticket files. This map never repeats it.

## Decisions so far

Facts found while planning (outside sources cited):

- pyrepnix 0.1.0 (installed at /usr/local/lib/python3.13/site-packages/pyrepnix) reads
  `[tool.pyrepnix]` with `categories` (`required`/`optional`/`off`), `severity-threshold`
  (`info`, `warning` or `error`) and `baseline.path` (default `.pyrepnix-baseline.json`).
  A finding's fingerprint hashes provider, rule, file, **line and column**
  (`pyrepnix/core/models.py`), so moving a baselined finding makes it new. The printed
  `N new` counts every finding not in the baseline whatever its severity, while the exit
  code counts only those at or above the threshold (`pyrepnix/check.py`, `run_check`):
  exit 0 when none is, 1 when one is, 2 when a declared tool is missing or a required
  category has no tool. Ruff findings are `warning`; bandit HIGH/MEDIUM/LOW map to
  error/warning/info. Source: the installed package's code.
- **This plan sets `severity-threshold = "info"`**, so the exit code and `N new` agree and
  a LOW finding counts like any other (spec.md § Decisions, "Every severity counts").
  Measured on a scratch copy with that setting, ruff `select = ["E9", "F"]`, bandit
  `skips = ["B101"]`, lint and code-security required and every other category off:
  `pyrepnix check --write-baseline` records 147 findings and `pyrepnix check` then exits 0
  printing `0 new`. Then, doing what ticket 02 does (a line added in `_run_row`, the three
  unused imports at the top of `run_flow` removed), it printed `2 new` and exited 1: the
  LOW B404 on `import subprocess` and the LOW B603 on `subprocess.run(...)` inside
  `_run_flow_process` moved. With `# nosec B404 - <reason>` and `# nosec B603 - <reason>`
  on those two lines it exited 0 printing `0 new, 141 in baseline, 6 resolved`.
- Baselined findings in files this plan edits: only `stepper/agent_api.py` (3 × F401 at the
  top of `run_flow`; B404 there and in `_run_flow_process`; B603 on its `subprocess.run`).
  `stepper/cli.py`, `stepper/engine/reporter/run_report_reporter.py` and `stepper/main.py`
  have none (ruff and bandit run on each while planning). Other baselined findings live in
  `stepper/engine/flowcheck.py`, `stepper/domains/mac/actions.py` and about twenty unit test
  files (`test_run_tools.py`, `test_run_report_reporter.py`, ...): new tests go in new files.
- Bandit rules new code will meet, all of which fail the gate here: B404 (`import
  subprocess`), B603 (a `subprocess` call without a shell), B607 (a program named without a
  full path, e.g. `taskkill`, `sips`, `powershell`), B105/B107 (a string literal assigned
  to, compared with or defaulted into a name holding `token`, `password` or `secret`;
  checked here: `TOKEN = "abc123"`, `def f(token="x")` and `token == "abc"` are each a LOW
  finding, `secrets.token_urlsafe(32)` is not), B108 (a string literal starting `/tmp`,
  MEDIUM). So tests make tokens with `secrets`, use `tmp_path`, and each intended
  subprocess line carries `# nosec <id> - <reason>`. The floor guard does not treat
  `# nosec` as a suppression (its pattern list in
  `.feature-flow/feature_flow/verify/floorguard.py` names `# noqa`, `# type: ignore` and
  others, not `nosec`); the reviewer judges each reason.
- Installed here: starlette 1.7.0, Jinja2 3.1.6, uvicorn 0.54.0, httpx2 2.13.1 (what
  starlette 1.7's TestClient imports), sse-starlette 3.4.11, mcp 2.3.0 (needs starlette,
  uvicorn, sse-starlette; not Jinja2), Pillow 13.0.0. The unit suite's own dependencies
  (pytest-asyncio, playwright, the AI clients) are not installed until Setup runs.
- Starlette 1.x: `TemplateResponse(request, name, context)`, lifespan instead of
  `on_startup`; `Jinja2Templates` autoescapes via `select_autoescape()`;
  `TrustedHostMiddleware` compares the host without the port (installed
  `starlette/middleware/trustedhost.py`), so the host:port check is our own middleware.
  docs: https://www.starlette.io/middleware/ (pure ASGI middleware is preferred over
  BaseHTTPMiddleware).
- TestClient's default `base_url` is `http://testserver`; lifespan runs only inside
  `with TestClient(app)`. docs: https://www.starlette.io/testclient/
- Desktop entry `Exec`: an argument with a space or any of `"` `` ` `` `$` `\` and other
  reserved characters is wrapped in double quotes, with `"`, `` ` ``, `$`, `\` escaped by a
  backslash; a literal `%` is `%%`. docs:
  https://specifications.freedesktop.org/desktop-entry-spec/latest/exec-variables.html
- `$XDG_CONFIG_HOME` defaults to `$HOME/.config`, `$XDG_DATA_HOME` to `$HOME/.local/share`;
  a relative value is invalid and ignored. docs:
  https://specifications.freedesktop.org/basedir/latest/
- macOS bundle: `Contents/Info.plist`, `Contents/MacOS/<executable>`,
  `Contents/Resources/<name>.icns`; keys `CFBundleName`, `CFBundleIdentifier`
  (reverse-DNS), `CFBundlePackageType` = `APPL`, `CFBundleExecutable`. docs:
  https://developer.apple.com/library/archive/documentation/CoreFoundation/Conceptual/CFBundles/BundleTypes/BundleTypes.html
  — `CFBundleIconFile` names the `.icns`: https://developer.apple.com/documentation/bundleresources/information-property-list/cfbundleiconfile
- An `.iconset` holds `icon_16x16.png`, `icon_16x16@2x.png`, `icon_32x32.png`,
  `icon_32x32@2x.png`, `icon_128x128.png`, `icon_128x128@2x.png`, `icon_256x256.png`,
  `icon_256x256@2x.png`, `icon_512x512.png`, `icon_512x512@2x.png`. docs:
  https://developer.apple.com/library/archive/documentation/Xcode/Reference/xcode_ref-Asset_Catalog_Format/IconSetType.html
- Windows shortcut: `WScript.Shell`'s `CreateShortcut(path.lnk)` with `TargetPath`,
  `Arguments`, `IconLocation`, `WorkingDirectory`, then `Save`. docs:
  https://learn.microsoft.com/en-ie/troubleshoot/windows-client/admin-development/create-desktop-shortcut-with-wsh
- No SVG renderer is installed (ImageMagick has no SVG delegate, no cairosvg). Playwright
  1.56.0 (a dependency, in requirements.txt) with the prebuilt Chromium at
  /opt/pw-browsers/chromium (`executable_path`, as `BROWSER_EXECUTABLE_PATH` does for runs)
  renders it: a 1024×1024 viewport holding the SVG as an `<img>`, then
  `page.screenshot(omit_background=True)`, wrote a 1024×1024 RGBA PNG whose corner pixel is
  `(0, 0, 0, 0)` (run while planning). `omit_background` "Hides default white background
  and allows capturing screenshots with transparency": the installed
  `playwright/sync_api/_generated.py` docstring; docs:
  https://playwright.dev/python/docs/api/class-page
- uvicorn 0.54.0 (installed): `Server(config).run(sockets=None)` accepts already-bound
  sockets (`inspect.signature(uvicorn.Server.run)` here, and `uvicorn/server.py`), and
  setting `server.should_exit = True` makes the serving loop end (`uvicorn/server.py`,
  `main_loop`/`on_tick`). Programmatic shutdown through `should_exit`:
  https://github.com/encode/uvicorn/discussions/1103
- `subprocess.Popen(start_new_session=True)` calls `setsid()` in the child (POSIX), so the
  child leads a new process group whose id is its pid; `CREATE_NEW_PROCESS_GROUP` makes a
  new process group on Windows; `DETACHED_PROCESS` means the child does not inherit the
  parent's console; `Popen.terminate()` is SIGTERM on POSIX and `TerminateProcess` (that
  one process only) on Windows. docs: https://docs.python.org/3/_sources/library/subprocess.rst.txt
- `CREATE_NO_WINDOW` "is ignored ... if it is used with either CREATE_NEW_CONSOLE or
  DETACHED_PROCESS", so ticket 09 uses `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` and
  not `CREATE_NO_WINDOW`. docs:
  https://learn.microsoft.com/en-ie/Windows/Win32/procthread/process-creation-flags
- `killpg(pgrp, sig)` sends the signal to every process in the group (Python's
  `os.killpg` wraps it). docs: https://man7.org/linux/man-pages/man3/killpg.3.html
- `taskkill /pid <id> /t /f`: `/t` "Ends the specified process and any child processes
  started by it", `/f` forces it. docs:
  https://learn.microsoft.com/windows-server/administration/windows-commands/taskkill
- Starlette 1.7.0 `StaticFiles(directory=..., check_dir=True)` raises `RuntimeError` at
  construction when the folder does not exist (installed `starlette/staticfiles.py`), so
  the folder must exist in the ticket that mounts it. docs:
  https://www.starlette.io/staticfiles/ — `StreamingResponse` takes an async generator or
  an iterator and streams it; `FileResponse` infers the media type from the path unless
  given one. docs: https://www.starlette.io/responses/
- Server-sent events: "if the connection between the client and server closes, the
  connection is restarted. The connection is terminated with the `.close()` method"; a
  named event is `event: <name>` then `data: <payload>` and a blank line; a line starting
  with `:` is a comment, usable as a keep-alive. docs:
  https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events

## Open questions

- user: `/mnt/project-files/stepper-ui/` also holds `icon.svg` and `icon-1024.png`, a
  polished variant of the checkpoint-path icon (gradient background) that differs from
  `design/icon-b.svg`. The brief names `icon-b.svg`, and the plan ships that. Say so if the
  polished variant was meant.
01 — pyrepnix gate configured (ruff E9+F, bandit skip B101, threshold info, lint+code-security required); baseline written once: 63 findings on this checkout (ticket said 147).
02 — step_row() shared by results.json and progress.jsonl; record_step appends a line; open() writes launch.json for a 32-hex STEPPER_RUN_TAG; discard() also removes a folder holding only a regular top-level launch.json; agent_api._run_steps falls back to progress.jsonl
03 — start_run (Popen, new session, STEPPER_RUN_TAG, output to a stepper-run-*.log file) and find_run (newest folder for the flow whose launch.json tag matches); run_flow and start_run share _run_command
03 — start_run/find_run in agent_api (non-blocking Popen, STEPPER_RUN_TAG); run folder claim in RunReportManager is now atomic (mkdir exist_ok=False)
04 — stepper/ui package: create_app (health, open-code, error.html, static), LocalOnly + CodeBook in security.py, `ui` extra and pins; create_app also takes `codes=`
05 — page shell (base.html, app.css, shell.js with stepper.theme/stepper.sidebar), GET /flows, /reports, / (303); no-project detected by list_runs `error`; `_page()` helper and `STATUSES` global for later pages
06 — GET /runs/{run_id} (run.html, lightbox.js) and the screenshot FileResponse route, both via agent_api.read_run/screenshot; any {"error"} is the 404 page; `skipped` added to STATUSES
06 — run report page, screenshot route, lightbox; the one Story 2 acceptance failure is /live (ticket 08), per po
05 — review fixes: sidebar focus ring #8AA6F7, filter focus kept via sessionStorage, tz-safe ago/duration, constant toggle names, aria-describedby on unavailable Run
07 — RunQueue in stepper/ui/runs.py: one lock, tick() starts/follows/ends, stop() kills the group outside the lock, max_queued counts queued jobs
07 — round 2: one unreadable run folder no longer stalls the queue; fullmatch on names; stop() leaves an already-ended run to its tick
08 — POST /runs, POST /jobs/{id}/stop, GET /live and the SSE GET /live/stream in app.py (lifespan ticks the queue every 0.25 s); form body parsed by hand (no python-multipart); live.js de-dupes steps by (job_id, num) and closes on `end`
09 — stepper/ui/server.py (state_dir, read_state, serve, open_ui, stop_ui), POST /quit added to app.py (it was missing), cmd_ui + ui parser; launcher flags are stubs exiting 2 until ticket 10
09 — a GET whose `code` does not redeem is 403 even with a valid cookie (po ruling); reload works because the 303 strips `code`.
10 — stepper/ui/launcher.py (build_launcher, install_launcher, uninstall_launcher), icon-1024.png + stepper.ico in static/; ours-check by bundle id / X-Stepper-Launcher=1 / install-shortcut.ps1 folder
10 — launcher builds per-OS files with build_launcher, installs only what it made (ownership marker checks); icon-1024.png and stepper.ico committed
10 — launcher hardened after review: curly quotes and BOM in the .ps1, desktop-entry escapes, only-ours icon removal, symlink refusal
11 — docs/ui.md written; CLAUDE.md (tree, routing, run commands, pyrepnix line) and README (UI section, docs row) updated
12 — bar recorded: unit suite 2759 passed (1 deselected), pyrepnix 0 new exit 0, plain pytest fails only the SKILL.md case
13 — acceptance round 1: the three tuple-list POST /runs tests ruled TEST WRONG by the po; no code change.
