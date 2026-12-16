# new-user-ready — Spec

## Problem

Stepper is meant to be ready for people who are not its author. A clean-environment
walkthrough of the published 0.1.2 wheel (2026-12-16: a fresh venv, an empty HOME, no
Playwright browsers) showed that a new user's first minutes go wrong:

- `stepper init`'s project README and help name `stepper run sd_happy_path`, and the wheel
  does not ship the sites (`pyproject.toml` excludes `stepper.sites.*`), so the first command
  a new user copies fails.
- `stepper list` in a new project shows only the db, http and noop smoke flows. Nothing
  shows a browser doing anything.
- Init's "Next" lines say `playwright install chromium`, but under pipx `playwright` is not on
  PATH. The user has to find the pipx venv's python and run `-m playwright`.
- `db_web_mixed` needs `--vars page_url=file://<site-packages path>`, which a user cannot know.
- `stepper --version` does not exist.
- There is no getting-started guide and no CHANGELOG.

## Goal and the bar

A fresh `pipx install 'playwright-stepper-framework[ui]'` works for a stranger. `stepper init`
makes a project holding an example web flow that passes in the first minute with no network,
no credentials and no site package. The browser installs with one command that needs no path.
`stepper --version` answers. The docs (a getting-started guide with UI screenshots, and a
CHANGELOG kept per release) say what to do.

**The bar.** All three must hold:

1. `BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium bash scripts/clean_install_check.sh`
   prints `CLEAN INSTALL OK`, after `stepper run hello_stepper` reports all steps passed and
   `stepper ui` answered.
2. `pytest stepper/tests/unit/` passes.
3. `pyrepnix check` reports no new findings. On this build host the untouched base already
   reports 91 "new" findings (see Decisions, "Reading the pyrepnix clause"), so here the bar
   is read as: no finding beyond those 91, and none in a file this feature adds or changes.

## Stories

### Story 1: A first flow that passes

**As a** new user who just installed Stepper, **I want** `stepper init` to give me a flow
that works, **so that** my first command succeeds and shows a browser doing something.

- [ ] `stepper init <folder>` creates `<folder>/domains/web/workflows/hello_stepper.json` and
      `<folder>/examples/hello.html`, and lists both among what it made.
- [ ] The flow's `variables.page_url` is the absolute `file://` URL of
      `<folder>/examples/hello.html`. Nothing needs to be typed to run it.
- [ ] Run from inside the folder (or with `STEPPER_HOME=<folder>`), `stepper list` shows
      `hello_stepper` in a `web` group.
- [ ] `stepper run hello_stepper` exits 0 and every step passes: it opens the page, fills the
      name field, clicks the button, asserts the greeting text, and saves a screenshot named
      `hello.png` in the run's `screenshots/` folder. It needs no network. (On a host without
      Playwright's own browser, set `BROWSER_EXECUTABLE_PATH`, e.g. `/opt/pw-browsers/chromium`.)
- [ ] `stepper validate` reports the flow valid.
- [ ] Init never overwrites a file: a second `stepper init` on the same folder makes nothing,
      and an edited `hello_stepper.json` or `hello.html` is left as it was.
- [ ] The project README that init writes, and init's "Next" lines, name only commands that
      work from the wheel: `stepper run hello_stepper`, `stepper ui`, `stepper list` (and
      `stepper install-browser`). Neither names `sd_happy_path` or `playwright install`.
- [ ] The first `stepper run` with no project (the "Make one here?" prompt) makes the same
      project, example flow included.

### Story 2: Install the browser without a path

**As a** user who installed with pipx, **I want** one Stepper command that installs the
browser, **so that** I never have to find the pipx venv's python.

- [ ] `stepper install-browser` runs `<the python running stepper> -m playwright install
      chromium`, streams its output to the terminal, and exits with its exit code.
- [ ] With `BROWSER_EXECUTABLE_PATH` set to a file that exists, it runs nothing, prints that
      nothing needs installing (naming the variable), and exits 0.
- [ ] `stepper init --browser` installs the browser after making the project;
      `stepper init --no-browser` does not, and prints `stepper install-browser` as the next
      step. The two flags cannot be given together (usage error, exit 2).
- [ ] With neither flag, at a terminal (stdin and stdout both a TTY), init asks
      `Install the browser now? [Y/n]`. Enter or `y` installs, `n` skips. Not at a terminal,
      init installs nothing and prints `stepper install-browser` as the next step.
- [ ] Init's exit code is 0 when the project was made, even when the browser install failed;
      it then prints that the install failed and to run `stepper install-browser` again.
- [ ] When a web flow cannot run because the browser is missing, the refusal message (from
      `stepper run`, `stepper validate` and the UI) says to run `stepper install-browser`, and
      no longer says `playwright install`.

### Story 3: Know the installed version

**As a** user reporting a problem, **I want** `stepper --version`, **so that** I can say
what I run.

- [ ] `stepper --version` prints `stepper <version>` (the installed distribution's version,
      e.g. `stepper 0.1.2`) and exits 0, with no project folder and no network.
- [ ] In a checkout that is not installed as a package, it prints `stepper` followed by
      `unknown (not installed)` and still exits 0.

### Story 4: Install the browser from the UI

**As a** user who lives in `stepper ui`, **I want** an "Install browser" button when the
browser is missing, **so that** I never need the terminal for it.

- [ ] When the browser check for the web domain reports a missing browser, the Flows page
      shows a notice that says so, with an "Install browser" button.
- [ ] When the browser is present (or `BROWSER_EXECUTABLE_PATH` points at a file that exists),
      no notice is shown.
- [ ] The button POSTs to `/browser/install`. The request passes the same checks as every
      other POST (host, session cookie, origin); without them it is refused (403) and nothing
      is started.
- [ ] A signed-in POST starts the same install `stepper install-browser` runs, in the
      background, and redirects (303) to `/flows`. While it runs, the Flows page shows that it
      is installing and the latest output lines, and reloads itself until it ends; then it
      shows whether it succeeded (and the last output lines when it failed).
- [ ] A POST while an install is already running starts no second one (409).

### Story 5: A changelog kept per release

**As a** user upgrading, **I want** a CHANGELOG, **so that** I know what changed.

- [ ] `CHANGELOG.md` at the repo root follows Keep a Changelog 1.1.0: `## [Unreleased]` first,
      then `## [0.1.5]` (this feature; pyproject's version becomes 0.1.5), `## [0.1.4]`,
      `## [0.1.3]`, `## [0.1.2]`, `## [0.1.1]`, `## [0.1.0]`, newest first, each with
      Added / Changed / Fixed style sections. Unreleased may be empty.
- [ ] A unit test fails when the version in `pyproject.toml` has no `## [<version>]` heading
      in `CHANGELOG.md`.

### Story 6: A clean install is checked, and documented

**As the** maintainer, **I want** a script and a CI job that install the built wheel the way a
stranger does, **so that** the first-minute path cannot silently break again.
(Checked by `scripts/clean_install_check.sh` and by reading the docs, not by acceptance tests.)

- [ ] `bash scripts/clean_install_check.sh` builds the wheel, installs it with the `[ui]` extra
      into a fresh venv with an empty HOME, and runs `stepper --version`,
      `stepper init --no-browser`, `stepper list` (must show `hello_stepper`),
      `stepper run hello_stepper` (all steps passed), then starts `stepper ui --no-browser`,
      checks it answers, stops it, and prints `CLEAN INSTALL OK`. Any failure exits non-zero
      and says which step failed.
- [ ] With `BROWSER_EXECUTABLE_PATH` set, the script uses it; unset, it runs
      `stepper install-browser` inside the fresh venv.
- [ ] A CI job runs the script on every push and pull request.
- [ ] `docs/getting-started.md` walks through install (pipx), init, install the browser, first
      run, open the UI, read a report, write your own flow, with screenshots of the UI (Flows,
      a run report, Live) under `docs/images/`, taken from a real local run. README links it
      near the top.

## Scope

In: the six stories above; removing the stray `stepper/bootstrap/pipeline.py.orig`; the
README's install lines that say `playwright install chromium` for an installed package.

Not in scope:
- The Stepper.app launcher fix and the 0.1.3/0.1.4 releases: another thread (PRs 73, 74,
  both merged). This plan writes their CHANGELOG entries and bumps the version to 0.1.5
  (the user asked for a bump); publishing the release is not in the plan.
- Making the shipped demo sites (saucedemo, ti, ...) installable into a project.
- Quieter console logging.
- A hands-on test on another person's Mac: done afterwards, by hand.
- Publishing to PyPI.
- An empty `reports/<run>/` left by a preflight refusal: already fixed in 0.1.2
  (`pipeline.prepare_run` calls `discard()`), per the brief.

## Happy path

1. `pipx install 'playwright-stepper-framework[ui]'` → `stepper` is on PATH.
2. `stepper --version` → `stepper 0.1.5` (or whatever is installed).
3. `stepper init ~/my-tests` → lists what it made, including
   `domains/web/workflows/hello_stepper.json` and `examples/hello.html` → asks
   `Install the browser now? [Y/n]` → Enter → Playwright's download output streams →
   "Next" lines: `cd ~/my-tests`, `stepper run hello_stepper`, `stepper ui`.
4. `cd ~/my-tests && stepper list` → a `web` group with `hello_stepper`.
5. `stepper run hello_stepper` → `Result: 5/5 passed`; the report and `hello.png` land under
   `reports/<run_id>/`.
6. `stepper ui` → the Flows page shows `hello_stepper`; Run → Live → the run report.

## Edge cases

| Trigger | Expected behaviour | Handled in ticket |
|---|---|---|
| `stepper init` on an existing project | Nothing is overwritten; files that are missing (e.g. the example on a 0.1.2 project) are added | 02 |
| User edited `hello_stepper.json`, re-runs init | File left as it is | 02 |
| User moves the project folder | `page_url` still names the old path; the run fails at `navigate`. The project README says to edit `page_url` (or delete the two files and re-run `stepper init`) | 02 |
| A path with spaces or non-ASCII characters | `page_url` is built with `Path.as_uri()`, so it is percent-encoded and opens | 02 |
| `--browser` and `--no-browser` together | argparse usage error, exit 2 | 08 |
| Init not at a TTY (CI, a script, an MCP client) | No prompt, no install; "Next" names `stepper install-browser` | 08 |
| Browser install fails (no network, disk full) | `install-browser` exits with Playwright's non-zero code; init still exits 0 and says to retry | 01, 08 |
| `BROWSER_EXECUTABLE_PATH` set to a file that exists | Nothing to install, said once, exit 0; UI shows no notice | 01, 03 |
| `BROWSER_EXECUTABLE_PATH` set to a missing file | A one-line warning that it does not exist, then the normal install | 01 |
| Ctrl-C during `install-browser` | The child gets the interrupt with the terminal; exit 130 as for other commands | 01 |
| UI POST without session cookie / wrong origin | 403 from `LocalOnly`, nothing started | 03 |
| Second UI POST while installing | 409, no second process | 03 |
| UI server stops mid-install | The child is terminated; the notice is back on the next start | 03 |
| Not installed as a package (bare checkout) | `--version` prints `stepper unknown (not installed)`, exit 0 | 01 |
| pyproject version bumped with no CHANGELOG heading | `test_changelog.py` fails, naming the version | 04 |

## Design

```
 stepper init ──► project.init_project ──► stepper.toml .env README.md
      │                 │                  domains/web/workflows/hello_stepper.json
      │                 └─ starter ───────► examples/hello.html
      │                    (page_url = examples/hello.html .as_uri())
      ├─ --browser / TTY "Y" ──┐
 stepper install-browser ──────┼──► browser.install_browser()
 UI POST /browser/install ─────┘        │  BROWSER_EXECUTABLE_PATH exists?
   (LocalOnly gate)                     │    yes ─► "nothing to install", 0
                                        └─ no ──► [sys.executable, -m,
                                                  playwright, install, chromium]
                                                  exit code ─► caller
 web preflight refusal ──► "run `stepper install-browser`"
 Flows page ──► launch.browser_preflight() ──► notice + button
```

- New module `stepper/bootstrap/browser.py` (standard library only): `install_command()`,
  `install_browser()`. The CLI, init and the UI all go through it, so "how to install the
  browser" lives in one place.
- New module `stepper/bootstrap/starter.py`: the example page's HTML and a function that
  returns the example flow for a given page URL. `project.init_project` writes both.
- `stepper/ui/browser_install.py`: one background install at a time, its state and the
  tail of its output, kept on `app.state`, stopped in the app's lifespan shutdown.
- `scripts/clean_install_check.sh` + a `clean-install` job in `.github/workflows/ci.yml`.

### Decisions

- **How the example flow names its page** — options: (A) init writes the absolute `file://`
  URL into the flow's `variables.page_url`; (B) teach the engine a project-relative URL form
  (a `{{project}}` token or relative `file:` paths in `navigate`). Chosen: A. Why: it needs no
  engine change and it was proven while planning (a scratch project under `/tmp` with the
  flow below listed under `web` and ran `5/5 passed` from a source checkout with
  `BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium`). B touches `navigate` and variable
  resolution for every flow to serve one example. Cost of A: a moved project folder keeps the
  old path; the README says how to fix it. Rejected: B.
- **Where the example flow lives** — the brief's assumption holds: `domains/web/workflows/`.
  `discovery._scan` treats any project `domains/<name>/` with a `workflows/` folder as a
  component; the package ships no `stepper/domains/web/workflows/` and no `register.py`, so the
  project's `web` is a new, code-free component (nothing to register) and `site_of` maps the
  flow to `web`. `load_run_settings("web")` finds no site config and uses engine defaults.
- **Where the example's text lives** — options: (A) Python string constants in a new
  `stepper/bootstrap/starter.py`; (B) data files (`starter/hello.html`,
  `starter/hello_stepper.json`) plus a new `package-data` pattern. Chosen: A. Why: the flow
  needs the URL filled in anyway, the files are small, and A needs no packaging change (and no
  `test_packaging.py` change). Rejected: B.
- **How `install-browser` is run** — Decided in the brief: `sys.executable -m playwright
  install chromium` (pipx exposes no `playwright` on PATH; docs: https://pipx.pypa.io/stable/reference/cli.html).
  The CLI lets the child inherit the terminal (output streams as Playwright prints it, progress
  bars included). The UI pipes it and keeps the last 30 lines.
- **What the UI checks to show the notice** — options: (A) `launch.browser_preflight()`
  directly, on each Flows page load; (B) only when `list_flows`' `not_ready_here` names `web`.
  Chosen: A. Why: the notice is about the browser, whatever flows exist, and the Install button
  only fixes that reason (B would also fire for an Electron CDP port, which installing cannot
  fix). `browser_preflight` is a directory lookup and cheap.
- **How the UI shows progress** — options: (A) the Flows page reads the install's state on
  each load and adds `<meta http-equiv="refresh" content="2">` while it runs; (B) a new SSE
  stream and JavaScript. Chosen: A. Why: no new script under the page's CSP
  (`script-src 'self'`; a meta refresh is not a script) and no new stream. Rejected: B.
- **`--version` source** — `importlib.metadata.version("playwright-stepper-framework")`,
  `PackageNotFoundError` → `unknown (not installed)` (docs:
  https://docs.python.org/3/library/importlib.metadata.html). Wired with argparse's
  `action="version"`, so it needs no project and loads no env.
- **How the clean check builds the wheel** — options: (A) `python3 -m pip wheel --no-deps`;
  (B) `python3 -m build`. Chosen: A. Why: pip is always there; `build` is another install.
  Rejected: B.
- **What CI installs before the clean check** — the integration job's proven
  `playwright install chromium --with-deps` (for the OS libraries Chromium needs on
  ubuntu-24.04), then the script with `BROWSER_EXECUTABLE_PATH` unset, so CI also exercises
  `stepper install-browser` inside the fresh venv with an empty HOME. The brief's assumption
  "CI has /opt/pw-browsers" is replaced: it does not (only this container does).
- **The fresh venv's Playwright is not pinned.** A pipx user gets the newest Playwright that
  satisfies `playwright>=1.56`; the check should see what they see. Checked while planning:
  Playwright 1.66.0 (newest on PyPI on 2026-12-16) drives this container's
  `/opt/pw-browsers/chromium` (build 1243).
- **Reading the pyrepnix clause** — on this host `pyrepnix check` (0.2.0, 0.2.1 and 0.2.2 all
  agree; bandit 1.8.6 and 1.9.4 alike) reports `151 findings (91 new, 60 in baseline, 3
  resolved)` on the untouched base: the committed `.pyrepnix-baseline.json` holds bandit
  findings for `poms/` only, while bandit now also scans `stepper/`. Earlier plans recorded
  `0 new` on another host. Rewriting the baseline would move a gate, which only the user may
  decide, so this plan does not; it gates on "no more than 91 new, none in a file this feature
  touches", and asks the user (map.md, Open questions). Every new `subprocess` line carries
  `# nosec <id> - <reason>` on the line bandit reports, as `stepper/ui/runs.py` does.
- **Stories and their review depth** — one story, `first-run` (tickets 01–03), reviewed
  `strict`. Its checklist names the two level 3 tickets in it: 02 (`init_project` writes into
  existing user folders, including the no-project path `stepper run` takes; it must never
  overwrite a file) and 03 (a POST that starts a process). It also changes the web preflight
  message every run reads. Tickets 04–08 stand alone: the changelog and the docs are level 1;
  the clean check is level 3 on its own because it adds a CI job (a gate) and may fix product
  code; 08 (init's browser offer, help text) was split out of 02 in review so each ticket
  covers one area, and stays out of the story because stories take consecutive numbers.
- **Who fixes what the clean check trips on** — options: (A) ticket 05 owns the fixes, with a
  `Touches` wide enough for every path a first-minute trip can land on (CLI, init, UI, web
  domain, engine, packaging) and blocked by every ticket that changes those paths; (B) a
  follow-up "fix the trips" ticket after 05. Chosen: A. Why: the trips are unknown until the
  script runs, so B would be a ticket with no checkable Done when; a probe while planning (map.md)
  found only `--version` missing on today's code, so the likely fixes are small and in this
  feature's own files. A trip outside 05's `Touches` is a re-plan. Rejected: B.

## Interfaces

CLI:
- `stepper --version` → stdout `stepper <version>`, exit 0.
- `stepper install-browser` → streams Playwright's output; exit = its exit code (0 when
  `BROWSER_EXECUTABLE_PATH` exists, with a line naming it).
- `stepper init [folder] [--browser | --no-browser]` → as today plus the example and the offer.
- `"install-browser"` is in `stepper.cli._COMMANDS`.

Python (for tests; standard library only):
- `stepper.bootstrap.browser.install_command() -> list[str]` →
  `[sys.executable, "-m", "playwright", "install", "chromium"]`. Tests replace it with
  `monkeypatch.setattr` to run something harmless (e.g. `[sys.executable, "-c", "print('ok')"]`);
  every caller (CLI, init, UI) looks it up through the module at call time.
- `stepper.bootstrap.browser.install_browser(*, on_line=None, on_start=None) -> int`: `on_line=None` lets the
  child inherit stdout/stderr; a callable gets each output line (stdout and stderr merged) as a
  `str` without its newline; `on_start`, when given, receives the child's `subprocess.Popen`.
  Returns the exit code; 0 without running anything when
  `BROWSER_EXECUTABLE_PATH` names an existing file.
- `stepper.domains.web.launch.browser_preflight(cfg_browser="chromium") -> list[str]`
  (exists today): the UI's Flows page calls it through the module at call time
  (`launch.browser_preflight()`, never a name imported into `stepper.ui.app`), so a test
  controls the notice with `monkeypatch.setattr("stepper.domains.web.launch.browser_preflight",
  lambda *a, **k: ["no browser"])` (shown) or `lambda *a, **k: []` (hidden). Tests that
  start an install also replace `stepper.bootstrap.browser.install_command`.
- `stepper.bootstrap.starter.HELLO_HTML: str` and
  `stepper.bootstrap.starter.hello_flow(page_url: str) -> dict`.
- `stepper.bootstrap.project.init_project(folder) -> (Path, list[str])`: `made` now also
  holds `examples/hello.html` and `domains/web/workflows/hello_stepper.json` when written.
- `stepper.bootstrap.project.is_source_checkout() -> bool` (exists today) and
  `stepper.cli._ensure_project(...)` (exists today): to reach "first `stepper run` with no
  project" from a source checkout, a test replaces `is_source_checkout` with
  `monkeypatch.setattr("stepper.bootstrap.project.is_source_checkout", lambda: False)` and
  drives `_ensure_project`; the cli looks it up through the module at call time.
- The TTY offer reads `sys.stdin.isatty()` / `sys.stdout.isatty()` and `builtins.input`
  (the repo's habit, as in `test_deletes.py`): tests fake both with `monkeypatch.setattr`.
- `stepper.cli.run_cli(pipeline, argv)` as today (tests pass
  `SimpleNamespace(load_env=lambda: None, _stepper_root=project.PACKAGE_ROOT)`).

HTTP (inside `stepper.ui.app.create_app(...)`, behind `LocalOnly`):
- `POST /browser/install` (no form fields) → 303 to `/flows`; 409 while one is running; 403
  without the session cookie or with a foreign origin.
- `GET /flows` → when `stepper.domains.web.launch.browser_preflight()` returns reasons or an
  install is running or just ended: a notice (`role="status"`) with the reason, the "Install
  browser" button (a `<form method="post" action="/browser/install">`), the running state and
  output tail, or the result.

Files:
- `<project>/domains/web/workflows/hello_stepper.json`, `<project>/examples/hello.html`.
- `CHANGELOG.md`, `docs/getting-started.md`, `docs/images/*.png`,
  `scripts/clean_install_check.sh`, `stepper/tests/unit/test_changelog.py`.

The example flow (proven while planning; the builder may reword descriptions):

```json
{"name": "Hello Stepper",
 "description": "Opens a page in this project, types a name, presses a button and checks the greeting. No network, no logins.",
 "variables": {"page_url": "<examples/hello.html as a file:// URI>", "name": "Ada"},
 "steps": [
  {"action": "navigate", "description": "Open the example page", "url": "{{page_url}}"},
  {"action": "fill", "description": "Type a name", "element": {"label": "Your name", "id": "name"}, "input_value": "{{name}}"},
  {"action": "click", "description": "Press Say hello", "element": {"role": "button", "name": "Say hello"}},
  {"action": "assert_text", "description": "The greeting shows", "element": {"id": "greeting"}, "extra": {"expected": "Hello, Ada!"}},
  {"action": "web_screenshot", "description": "Keep a picture of the page", "extra": {"name": "hello"}}
 ]}
```

## Migration and compatibility

- A 0.1.2 project gets the example on its next `stepper init` (missing files are added,
  nothing is overwritten). Nothing else in an existing project changes.
- The preflight message text changes; `test_domain_preflight.py` and
  `test_project_folder.py` pin the old text and change with it.
- `stepper init` with no flags in a script behaves as before (no prompt off a TTY) apart from
  writing the example.

## Risks

- A browser download in a unit test — every test that reaches the install replaces
  `browser.install_command` (and the TTY checks) first; no test runs Playwright's installer.
- The UI starts a process from a POST — it takes no input, sits behind `LocalOnly`, and only
  one runs at a time (ticket 03 is level 3).
- The clean check needs PyPI (the fresh venv installs dependencies) — that is the point of
  it; on a host without the network it fails at the install step and says so.
- Docs screenshots go stale — they are taken once, from a real run, for this release;
  retaking them is by hand.
