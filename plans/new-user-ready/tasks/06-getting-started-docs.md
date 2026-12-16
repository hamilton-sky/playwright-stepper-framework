# Write docs/getting-started.md with real UI screenshots, and fix the install lines in the docs

Type: task
Status: resolved
Blocked by: 02, 03, 04, 05, 08
Test first: no
Level: 1
Builder: docs
Touches: docs/getting-started.md, docs/images/, README.md, docs/ui.md, CLAUDE.md

A new user has no guide, and the README still tells a pipx user to type the pipx venv's path
to install the browser (spec.md § Story 6, § Happy path).

- `docs/getting-started.md` (new), in this order: install with pipx
  (`pipx install 'playwright-stepper-framework[ui]'`, and plain `pip` in a venv as the
  alternative); `stepper --version`; `stepper init ~/my-tests` (what it makes, the browser
  question, `--browser` / `--no-browser`); `stepper install-browser` (and
  `BROWSER_EXECUTABLE_PATH` for a browser you already have); the first run
  (`stepper run hello_stepper`, what it does, where the report lands); open the UI
  (`stepper ui`, the Install browser notice, Run, Live); read a report (the run page,
  `reports/<run_id>/`, `stepper runs`); write your own flow (copy `hello_stepper.json`, the
  blocks: `stepper book start-here`, `stepper blocks`, `stepper validate`); where to go next
  (docs/ui.md, docs/adding-your-app.md, CHANGELOG.md). Every command in it must work from the
  wheel: no `python stepper/main.py`, no `sd_happy_path`, no `playwright install`.
- Screenshots under `docs/images/` (PNG, each under about 300 KB): the Flows page with
  `hello_stepper`, a passed `hello_stepper` run report, and Live (a finished run stays on Live
  for 120 s). Take them from a real local run: a project made by `stepper init` under `/tmp`,
  `BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium`, `stepper ui --no-browser`, and a
  headless Playwright page opened at the sign-in URL the server hands out (see
  `stepper/ui/server.py`, `_code_url`). The capture script stays out of the repo. Each image
  has alt text in the guide.
- `README.md`: a link to the guide near the top (before "Quick Start"); the installed-package
  section and the pipx paragraph say `stepper install-browser` instead of
  `playwright install chromium` and the pipx venv path; mention `stepper --version` and
  `CHANGELOG.md`. The source-checkout Quick Start may keep `playwright install chromium`
  (there `playwright` is on PATH).
- `docs/ui.md`: the browser notice and its Install browser button (what it runs, one at a
  time, behind the same sign-in as every other action).
- `CLAUDE.md`: `stepper install-browser`, `stepper --version` and
  `bash scripts/clean_install_check.sh` under Run Commands; the new `docs/getting-started.md` in the
  directory tree. Every backticked path it names must exist (`test_doc_paths_exist.py`).

## Not in this ticket

- `CHANGELOG.md` itself: ticket 04.
- The project README that `stepper init` writes: ticket 02.
- A script that retakes the screenshots: dropped (see map.md); they are retaken by hand.

## Done when

- The new `docs/getting-started.md` exists and names `stepper install-browser`,
  `stepper run hello_stepper` and `stepper ui`, and does not contain `sd_happy_path`,
  `playwright install` or `python stepper/main.py`.
- `docs/images/` holds at least three PNGs, and every image the guide links exists.
- `README.md` links the new `docs/getting-started.md` within its first 60 lines and no longer contains
  `pipx environment --value PIPX_HOME`.
- `python3 -m pytest stepper/tests/unit/test_doc_paths_exist.py -q --deselect "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]"`
  passes.

```check
# The conductor runs this block before review.
$ grep -c -E "stepper install-browser|stepper run hello_stepper|stepper ui" docs/getting-started.md
exit 0
$ grep -n -E "sd_happy_path|playwright install|python stepper/main.py" docs/getting-started.md
exit nonzero
$ python3 -c "import pathlib; n=len(list(pathlib.Path('docs/images').glob('*.png'))); print('pngs', n); assert n >= 3"
prints pngs
$ python3 -c "import re,pathlib; t=pathlib.Path('docs/getting-started.md').read_text(); m=re.findall(r'\]\((images/[^)]+)\)', t); missing=[p for p in m if not (pathlib.Path('docs')/p).is_file()]; print('images', len(m), 'missing', missing); assert m and not missing"
prints missing []
$ bash -c 'head -60 README.md | grep -c "docs/getting-started.md"'
exit 0
$ grep -n "pipx environment --value PIPX_HOME" README.md
exit nonzero
$ python3 -m pytest stepper/tests/unit/test_doc_paths_exist.py -q --deselect "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]"
prints passed
```

## Reference

- spec.md § Happy path, § Story 6; the brief's list of what a new user tripped on (spec.md
  § Problem)
- `docs/ui.md`, `README.md` ("Installed as a package", the pipx paragraph),
  `stepper/ui/server.py` (`serve`, `_code_url`)

## Answer

**Built**: `docs/getting-started.md` (new); `docs/images/getting-started-flows.png`, `getting-started-live.png`, `getting-started-report.png` (new, 2x, 1280x800 viewport, 198-251 KB each); `README.md` (guide link at line 38, `stepper install-browser` in the package section and the pipx paragraph, `stepper --version`, CHANGELOG link); `docs/ui.md` (a "The browser notice" section); `CLAUDE.md` (`stepper --version`, `stepper install-browser`, `bash scripts/clean_install_check.sh`, the guide and the script in the tree).

**Proof**: each `check` command run now: the grep count printed 6 (exit 0); the forbidden-words grep printed nothing (exit 1); `docs/images` holds 3 PNGs; `images 3 missing []`; the README grep in `head -60` printed 1; the PIPX_HOME grep printed nothing (exit 1); `test_doc_paths_exist.py` with the one deselect: `36 passed, 1 deselected`.

**Decisions**: the images came from a wheel built with `pip wheel --no-deps`, installed into a venv (system site packages), `stepper init --no-browser` under `/tmp/gs`, `BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium`, `stepper ui --no-browser` and a headless Playwright page opened at `server._code_url`'s sign-in URL, so the Flows page shows 5 flows, not the checkout's 32. The Flows shot is the list view: in cards view the `web` group is below the fold, and the Last run tile names hello_stepper. The browser notice is not pictured (it needs the preflight faked); ticket allowed three images. The capture script is in `/tmp/gs`, outside the repo.

**Shortcuts taken**: the `stepper install-browser` download itself was not run (cdn.playwright.dev is blocked); the guide's statements about it come from `stepper/bootstrap/browser.py` and `--help`. Screenshots are retaken by hand.

**For later tickets**: CHANGELOG's Unreleased entry for the guide already exists (ticket 04). Ticket 07 should re-run the doc-path test.

Handoff: the guide, three real screenshots and the README/ui.md/CLAUDE.md fixes are in; no code changed.
