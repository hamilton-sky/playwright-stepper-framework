# Add scripts/clean_install_check.sh and a CI job that runs it

Type: task
Status: resolved
Blocked by: 01, 02, 03, 04, 08
Test first: no
Level: 3
Builder: backend
Floor: allow config
Touches: scripts/clean_install_check.sh, .github/workflows/ci.yml, stepper/cli.py, stepper/bootstrap/, stepper/ui/, stepper/domains/web/, stepper/engine/, pyproject.toml, stepper/tests/unit/test_packaging.py, stepper/tests/unit/test_clean_install_fixes.py

The walkthrough that found this feature's problems was done by hand. This ticket makes it a
script and a CI job, so the first-minute path of a stranger cannot silently break again
(spec.md § Story 6, § Decisions "How the clean check builds the wheel", "What CI installs
before the clean check", "The fresh venv's Playwright is not pinned"). `Floor: allow config`
because the brief asks for a CI job, which edits `.github/workflows/ci.yml`. Level 3: it adds
a gate.

`scripts/clean_install_check.sh` (new, bash, `set -euo pipefail`, runnable from the repo top
on Linux and macOS):
1. Make a temp folder; remove it, and stop the UI, in an `EXIT` trap.
2. Build the wheel: `python3 -m pip wheel --no-deps -w <tmp>/dist .`.
3. `python3 -m venv <tmp>/venv`; install `"<wheel>[ui]"` into it (the newest dependencies,
   as pipx would; no constraints file).
4. From here on run with `HOME=<tmp>/home` (an empty folder) and `cd <tmp>` (outside the
   repo), with the venv's `bin/stepper`:
   - `stepper --version` (must print `stepper ` and a version, not `unknown`);
   - `stepper init <tmp>/proj --no-browser`;
   - in `<tmp>/proj`: `stepper list`, which must list `hello_stepper`;
   - if `BROWSER_EXECUTABLE_PATH` is set, keep it; else run `stepper install-browser`;
   - `stepper run hello_stepper`, which must exit 0 and print that every step passed;
   - `stepper ui --no-browser --port <a free port>` in the background, poll until it answers
     (HTTP 403 to a request with no sign-in, as `publish.yml` checks) for up to 30 s, then
     `stepper ui --stop`.
5. Print `CLEAN INSTALL OK` last. Before each step print one line naming it, so a failure
   says where it stopped; any failure exits non-zero.

`.github/workflows/ci.yml`: a `clean-install` job on `ubuntu-24.04` (Playwright has no
chromium build for ubuntu-latest, see the integration job's comment), on the same triggers,
that sets up Python 3.11, installs the OS libraries Chromium needs the way the integration
job does (`pip install -r requirements.txt` then `playwright install chromium --with-deps`),
and runs the new `bash scripts/clean_install_check.sh` with `BROWSER_EXECUTABLE_PATH` unset, so it also
proves `stepper install-browser` in the fresh venv.

**Fix whatever the script trips on** (the brief). The fix goes in the product, never a
workaround in the script, and each fix outside the script comes with a test in
`stepper/tests/unit/test_clean_install_fixes.py` (new; make it only if a fix is needed) or in
`test_packaging.py` (for a file the wheel must ship). `Touches` covers every place a trip on
this path can reasonably land: the CLI and init (`stepper/cli.py`, `stepper/bootstrap/`), the
UI and its server (`stepper/ui/`), the web domain's launch and preflight
(`stepper/domains/web/`), the engine a run goes through (`stepper/engine/`), and packaging
(`pyproject.toml`'s package-data). It is blocked by every ticket that changes those paths, so
nothing else is in flight there. Probed while planning: a wheel built from the 0.1.2 source,
installed with `[ui]` into a fresh venv with an empty HOME (Playwright 1.66.0, starlette
1.10.0, uvicorn 0.57.0), with the example flow and page written by hand into a project,
listed `hello_stepper` under `web`, ran it `5/5 passed` (with `hello.png`), and
`stepper ui --no-browser` answered 403 within 2 s; only `--version` was missing. So the trips
left to expect are in this feature's own new code. If a trip needs a file outside `Touches`,
record it in the Answer and in `learnings.md` with the failing step's output: that is a
re-plan, which adds a fix ticket.

## Not in this ticket

- `publish.yml`'s own wheel smoke test: it stays as it is.
- The docs that mention the script: ticket 06.
- Publishing to PyPI: out of scope.

## Done when

- `BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium bash scripts/clean_install_check.sh` (new)
  exits 0 and its last line is `CLEAN INSTALL OK`.
- `python3 -c "import yaml; d=yaml.safe_load(open('.github/workflows/ci.yml')); print(sorted(d['jobs']))"`
  lists the new `clean-install` job, and its steps run `scripts/clean_install_check.sh`.
- `bash -n scripts/clean_install_check.sh` exits 0 on the new script.
- Every fix this ticket makes outside the script has a test, and all existing tests still pass.

```check
# The conductor runs this block before review.
$ bash -n scripts/clean_install_check.sh
$ python3 -c "import yaml; d=yaml.safe_load(open('.github/workflows/ci.yml')); j=d['jobs']['clean-install']; print('clean-install', any('clean_install_check.sh' in (s.get('run') or '') for s in j['steps']))"
prints clean-install True
$ bash -c 'BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium bash scripts/clean_install_check.sh 2>&1 | tail -1'
prints CLEAN INSTALL OK
needs network (PyPI) and a chromium binary at /opt/pw-browsers/chromium
```

## Reference

- spec.md § Story 6, § Decisions, § Risks
- `.github/workflows/publish.yml` (the existing wheel smoke test: venv, init, run, UI 403),
  `.github/workflows/ci.yml` (the integration job's browser install), `stepper/ui/server.py`
  (`serve`, `stop_ui`)

## Answer

**Built**: `scripts/clean_install_check.sh` (new) and a `clean-install` job in `.github/workflows/ci.yml`. No product fix was needed, so no `test_clean_install_fixes.py`.

**Proof**:
- `bash -n scripts/clean_install_check.sh` exit 0.
- `BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium bash scripts/clean_install_check.sh` exit 0; last line `CLEAN INSTALL OK`; the run printed `Result: 5/5 passed  (0 failed)` and `stepper ui stopped`. Run twice (once piped to `tail`, once to a file with `$?` read).
- yaml check printed `['clean-install', 'integration-tests', 'unit-tests'] True`.
- `pytest test_packaging.py test_install_browser.py test_domain_preflight.py`: all passed. The whole suite is left to the conductor's gate.

**Decisions**: the script unsets `XDG_CONFIG_HOME`, `PLAYWRIGHT_BROWSERS_PATH` and `STEPPER_HOME` so the empty HOME is the only source of state (the UI state file honours XDG_CONFIG_HOME). The job sets `BROWSER_EXECUTABLE_PATH: ""`; the script tests it with `-n`, so empty means unset and `stepper install-browser` runs.

**Shortcuts taken**: the `stepper install-browser` branch (no `BROWSER_EXECUTABLE_PATH`) could not be run here, since cdn.playwright.dev is blocked; only CI exercises it. The script does not check that `--version` matches pyproject.

**For later tickets**: ticket 06 can name `bash scripts/clean_install_check.sh`; it needs PyPI, and a chromium (or `stepper install-browser`).

Handoff: the clean-install script and CI job exist and pass here with the pre-installed chromium; no trips were found on the path.

**Review fixes** (round 1, gate failures in test_layout_pinned and test_run_config): cause was test pollution from `test_init_browser_offer.py::test_first_run_prompt_asks_the_same_question`. `_ensure_project` writes `os.environ[STEPPER_HOME]` itself; the test's `finally: monkeypatch.delenv` recorded that value and restored it at teardown, leaving a temp project mounted for later tests. Fixed by `monkeypatch.setenv(ENV_VAR, "")` before the call (teardown now removes it) and dropping the try/finally.
Extra file: stepper/tests/unit/test_init_browser_offer.py - the leaking test lives there (ticket 08's file)
Also: the script now remembers any `build/` or `*.egg-info` in the checkout before the wheel build and removes only what it made, in the EXIT trap, and `cd`s to the repo first so cleanup prints no getcwd errors (last line stays `CLEAN INSTALL OK`).
Proof: `pytest test_init_browser_offer.py test_layout_pinned.py -p no:randomly` 31 passed; the script exits with last line `CLEAN INSTALL OK` and leaves no build/ or egg-info; the full unit suite in the gate order: `3223 passed, 1 skipped, 1 deselected`.

Handoff: the clean-install script and CI job exist and pass here with the pre-installed chromium; no trips were found on the path.

## Review findings (round 1, gate (full))

gate: output in /home/claude/playwright-stepper-framework/.feature-flow/state/gate-new-user-ready.log
gate: attempt output in /home/claude/playwright-stepper-framework/.feature-flow/state/gate-attempts/gate-new-user-ready.log.d/tmp77aniikx.log
gate: Build: python3 -m compileall -q stepper poms
gate: Test: python3 -m pytest stepper/tests/unit/ -q --deselect "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]"
gate: Test failed after 1m34s. the last lines of its output:
E         Use -v to get more diff

stepper/tests/unit/test_run_config.py:89: AssertionError
_______ test_screenshot_fallback_uses_the_runs_own_site_not_openlibrary ________

    def test_screenshot_fallback_uses_the_runs_own_site_not_openlibrary():
        """Regression: the fallback was hardcoded to openlibrary for every site."""
        cfg = RunConfig(workflow_path="stepper/sites/saucedemo/workflows/sd_happy_path.json")
    
        fallback = resolve_screenshots_dir(cfg, None)
    
>       assert fallback.parts[-3:] == ("saucedemo", "artifacts", "screenshots")
E       AssertionError: assert ('artifacts',...'screenshots') == ('saucedemo',...'screenshots')
E         
E         At index 0 diff: 'artifacts' != 'saucedemo'
E         Use -v to get more diff

stepper/tests/unit/test_run_config.py:138: AssertionError
__________ test_screenshot_fallback_when_the_reporter_has_no_test_dir __________

    def test_screenshot_fallback_when_the_reporter_has_no_test_dir():
        cfg = RunConfig(workflow_path="stepper/sites/phptravels/workflows/hotel_booking.json")
        reporter = SimpleNamespace(manager=SimpleNamespace(current_test_dir=None))
    
>       assert resolve_screenshots_dir(cfg, reporter).parts[-3:] == (
            "phptravels", "artifacts", "screenshots"
        )
E       AssertionError: assert ('artifacts',...'screenshots') == ('phptravels'...'screenshots')
E         
E         At index 0 diff: 'artifacts' != 'phptravels'
E         Use -v to get more diff

stepper/tests/unit/test_run_config.py:146: AssertionError
=========================== short test summary info ============================
FAILED stepper/tests/unit/test_layout_pinned.py::test_every_component_is_discovered
FAILED stepper/tests/unit/test_layout_pinned.py::test_the_workflow_count_is_exact
FAILED stepper/tests/unit/test_run_config.py::test_artifact_path_lands_in_the_runs_own_site
FAILED stepper/tests/unit/test_run_config.py::test_screenshot_fallback_uses_the_runs_own_site_not_openlibrary
FAILED stepper/tests/unit/test_run_config.py::test_screenshot_fallback_when_the_reporter_has_no_test_dir
5 failed, 3218 passed, 1 skipped, 1 deselected in 91.68s (0:01:31)

## Review findings (round 1, gate (full))

gate: output in /home/claude/playwright-stepper-framework/.feature-flow/state/gate-new-user-ready.log
gate: attempt output in /home/claude/playwright-stepper-framework/.feature-flow/state/gate-attempts/gate-new-user-ready.log.d/tmp77aniikx.log
gate: Build: python3 -m compileall -q stepper poms
gate: Test: python3 -m pytest stepper/tests/unit/ -q --deselect "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]"
gate: Test failed after 1m34s. the last lines of its output:
E         Use -v to get more diff

stepper/tests/unit/test_run_config.py:89: AssertionError
_______ test_screenshot_fallback_uses_the_runs_own_site_not_openlibrary ________

    def test_screenshot_fallback_uses_the_runs_own_site_not_openlibrary():
        """Regression: the fallback was hardcoded to openlibrary for every site."""
        cfg = RunConfig(workflow_path="stepper/sites/saucedemo/workflows/sd_happy_path.json")
    
        fallback = resolve_screenshots_dir(cfg, None)
    
>       assert fallback.parts[-3:] == ("saucedemo", "artifacts", "screenshots")
E       AssertionError: assert ('artifacts',...'screenshots') == ('saucedemo',...'screenshots')
E         
E         At index 0 diff: 'artifacts' != 'saucedemo'
E         Use -v to get more diff

stepper/tests/unit/test_run_config.py:138: AssertionError
__________ test_screenshot_fallback_when_the_reporter_has_no_test_dir __________

    def test_screenshot_fallback_when_the_reporter_has_no_test_dir():
        cfg = RunConfig(workflow_path="stepper/sites/phptravels/workflows/hotel_booking.json")
        reporter = SimpleNamespace(manager=SimpleNamespace(current_test_dir=None))
    
>       assert resolve_screenshots_dir(cfg, reporter).parts[-3:] == (
            "phptravels", "artifacts", "screenshots"
        )
E       AssertionError: assert ('artifacts',...'screenshots') == ('phptravels'...'screenshots')
E         
E         At index 0 diff: 'artifacts' != 'phptravels'
E         Use -v to get more diff

stepper/tests/unit/test_run_config.py:146: AssertionError
=========================== short test summary info ============================
FAILED stepper/tests/unit/test_layout_pinned.py::test_every_component_is_discovered
FAILED stepper/tests/unit/test_layout_pinned.py::test_the_workflow_count_is_exact
FAILED stepper/tests/unit/test_run_config.py::test_artifact_path_lands_in_the_runs_own_site
FAILED stepper/tests/unit/test_run_config.py::test_screenshot_fallback_uses_the_runs_own_site_not_openlibrary
FAILED stepper/tests/unit/test_run_config.py::test_screenshot_fallback_when_the_reporter_has_no_test_dir
5 failed, 3218 passed, 1 skipped, 1 deselected in 91.68s (0:01:31)
