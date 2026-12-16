# Map: new-user-ready

## Destination

A fresh `pipx install 'playwright-stepper-framework[ui]'` works for someone who is not the
author. `stepper init` makes a project with a self-contained example web flow
(`hello_stepper`, its page copied into the project) that passes in the first minute, and offers
to install the browser through `stepper install-browser`, which needs no pipx venv path. The
web preflight refusal and the UI (a notice with an "Install browser" button) point at the same
install. `stepper --version` answers. `CHANGELOG.md` is kept per release (a unit test holds it
to pyproject's version), `docs/getting-started.md` walks a new user through it with real UI
screenshots, and `scripts/clean_install_check.sh` plus a CI job prove the path from a built
wheel in a fresh venv with an empty HOME.

**The bar.** `BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium bash scripts/clean_install_check.sh`
prints `CLEAN INSTALL OK` after `stepper run hello_stepper` reports all steps passed and
`stepper ui` answered; `pytest stepper/tests/unit/` passes; `pyrepnix check` reports no new
findings beyond the 91 the untouched base reports on this host, and none in a file this
feature adds or changes (spec.md § Decisions). Ticket 07 runs it.

## How to work this

- See what is ready: `python3 scripts/flow-status.py new-user-ready`. Take the lowest numbered READY ticket.
- Claim: set `Status: claimed` in the ticket and save before starting.
- Resolve: write the result under `## Answer`, set `Status: resolved`, then add one line to
  Decisions so far below.
- See the graph: `python3 scripts/flow-status.py new-user-ready --mermaid` (coloured by status, drawn on demand).
- Commands live in `commands.md` (frozen). Lessons live in `learnings.md` (append only).
- Status lives only in the ticket files. This map never repeats it.

## Decisions so far

- plan — the example flow lives in `<project>/domains/web/workflows/` (discovery picks it up as
  a code-free `web` component) and names its page by an absolute `file://` URL that init writes;
  proven while planning with a scratch project: `Result: 5/5 passed`.
- plan — pipx exposes only the main package's apps on PATH, so `playwright` is not there
  (docs: https://pipx.pypa.io/stable/reference/cli.html); `python -m playwright install
  chromium` is Playwright's documented entry point and browsers go to a per-user cache
  (`~/.cache/ms-playwright`, `~/Library/Caches/ms-playwright`) unless `PLAYWRIGHT_BROWSERS_PATH`
  says otherwise (docs: https://playwright.dev/python/docs/browsers). Playwright has no public
  Python API to install browsers (https://github.com/microsoft/playwright-python/issues/1322).
- plan — `importlib.metadata.version(name)` returns the installed version and raises
  `PackageNotFoundError` when it is not installed (docs:
  https://docs.python.org/3/library/importlib.metadata.html).
- plan — Keep a Changelog 1.1.0: `## [Unreleased]` first, then `## [X.Y.Z] - YYYY-MM-DD`
  newest first, sections Added / Changed / Deprecated / Removed / Fixed / Security, compare
  links at the bottom (docs: https://keepachangelog.com/en/1.1.0/).
- plan — the repo has no git tags. Version history from `pyproject.toml`: 0.1.0 from
  2026-09-22 (`aa348fc`, PR #23 era), 0.1.1 in `a82aaae` (PR #60, 2026-12-14), 0.1.2 in
  `84c8f1f` (2026-12-16). 0.1.3 is PR 73 (open on 2026-12-16): the UI design pass (#72) and
  `stepper ui --open` waiting 60 s instead of 15 s.
- plan — CI has no `/opt/pw-browsers`; `ci.yml`'s integration job installs chromium with
  `playwright install chromium --with-deps` on `ubuntu-24.04` (Playwright 1.56 has no build for
  ubuntu-latest). `publish.yml` already smoke-tests a wheel in `/tmp/v` and expects
  `stepper ui --no-browser` to answer 403 to an unsigned request: the model for the clean check.
- plan — Playwright 1.66.0 (newest on PyPI, 2026-12-16) drives `/opt/pw-browsers/chromium`
  (build 1243) on this host.
- plan — a `<meta http-equiv="refresh">` is not governed by the UI's CSP (`script-src
  'self'` and the rest of `stepper/ui/security.py`'s `SECURITY_HEADERS`): CSP has no directive
  over meta refresh (docs: https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/Content-Security-Policy,
  the directive list; HTML's refresh pragma: https://html.spec.whatwg.org/multipage/semantics.html#attr-meta-http-equiv-refresh).
  Proven on this host because those hosts were not reachable from it: a stdlib server sending
  that exact CSP header and a page with `<meta http-equiv="refresh" content="1;url=/done">`,
  opened by Playwright 1.66.0 in `/opt/pw-browsers/chromium`, printed `REFRESHED
  http://127.0.0.1:8732/done`. Ticket 03's progress design rests on it.
- plan — `pip wheel --no-deps -w <dir> .` builds only this project's wheel into `<dir>`
  (docs: https://pip.pypa.io/en/stable/cli/pip_wheel/; `pip wheel --help` here: `--no-deps
  Don't install package dependencies`, `-w, --wheel-dir <dir>`). Proven: from a copy of the
  source it wrote `playwright_stepper_framework-0.1.2-py3-none-any.whl`. Ticket 05 uses it.
- plan — the clean path probed on today's code (2026-12-16): that wheel installed with `[ui]`
  into a fresh venv with an empty HOME (Playwright 1.66.0, starlette 1.10.0, uvicorn 0.57.0);
  `stepper init`; the example flow and page written by hand into the project; `stepper list`
  showed `hello_stepper` under `web`; `BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium
  stepper run hello_stepper` passed 5/5 with `screenshots/hello.png`; `stepper ui
  --no-browser` answered 403 within 2 s. Only `stepper --version` failed (not yet built).
- plan — adding the two example files in `init_project` (a scratch copy) breaks no existing
  unit test: `3154 passed, 1 skipped, 1 deselected`.
- plan — `pyrepnix check` on the untouched base here: `151 findings (91 new, 60 in baseline,
  3 resolved)`; the baseline's bandit entries cover `poms/` only.
- 01 — `stepper.bootstrap.browser` (`install_command`, `install_browser(on_line, on_start)`), `stepper install-browser` and `stepper --version` exist; the preflight message names `stepper install-browser`; `pipeline.py.orig` removed.
- 02 — `starter.HELLO_HTML`/`hello_flow(page_url)`; `init_project` writes `examples/hello.html` and `domains/web/workflows/hello_stepper.json` (never overwriting); the project README names `stepper run hello_stepper` and `stepper install-browser`.
- 03 — `stepper/ui/browser_install.py` `BrowserInstall`; `POST /browser/install` (303, 409 while running); the Flows page shows a notice from `launch.browser_preflight()` with a meta-refresh while installing.
- 04 — CHANGELOG.md (Keep a Changelog, 7 headings: Unreleased + 0.1.5..0.1.0) and test_changelog.py; pyproject is 0.1.5; the ticket's "grep -c prints 5" was stale (7 is right).

## Open questions

- Decided (session, for the user's "use the new version of pyrepnix"): pyrepnix 0.2.2 gates each
  ticket as `Security: pyrepnix check --changed origin/main`; the baseline is not rewritten here.
- The 0.1.3 CHANGELOG entry's date: ticket 04 uses PR 73's merge date if it has merged by
  then, otherwise writes the entry without a date and says so in its Answer.
08 — `init` takes --browser/--no-browser; one `_offer_browser` helper serves `init` and the first-run prompt; Next lines and help name hello_stepper.
05 — scripts/clean_install_check.sh and a ci.yml clean-install job added; the script found no trips, so no product fix.
06 — docs/getting-started.md with three screenshots from a wheel install; README, docs/ui.md and CLAUDE.md name `stepper install-browser` and `--version`.
07 — bar run at 049b6b8: clean install OK, unit suite 3223 passed (only the known SKILL.md failure), pyrepnix 0 new / 60 baseline (not 91 on this host now).
08 — po ruled both failing acceptance tests TEST WRONG (tester fixes them); no product change.
