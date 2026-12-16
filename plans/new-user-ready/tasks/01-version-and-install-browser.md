# Add `stepper --version` and `stepper install-browser`, and point the web preflight at it

Type: task
Status: open
Blocked by: —
Test first: yes
Level: 3
Story: first-run
Builder: backend
Acceptance: python3 -m pytest plans/new-user-ready/acceptance/test_story_3_know_the_installed_version.py -q
Touches: stepper/bootstrap/browser.py, stepper/cli.py, stepper/domains/web/launch.py, stepper/bootstrap/pipeline.py.orig, stepper/tests/unit/test_install_browser.py, stepper/tests/unit/test_cli.py, stepper/tests/unit/test_domain_preflight.py

Under pipx `playwright` is not on PATH, so the preflight's "run `playwright install
chromium`" sends a new user hunting for the pipx venv's python. This ticket adds one command
that installs the browser with the python already running Stepper, plus `--version`
(spec.md § Stories 2 and 3, § Interfaces).

Add `stepper/bootstrap/browser.py` (new, standard library only):
- `install_command() -> list[str]`: `[sys.executable, "-m", "playwright", "install",
  "chromium"]`.
- `install_browser(*, on_line=None, on_start=None) -> int`: if `BROWSER_EXECUTABLE_PATH` (stripped) names a
  file that exists, print one line saying it is set, naming it, and that nothing needs
  installing, and return 0 without starting anything. If it is set but the file does not
  exist, print a one-line warning and go on. Otherwise run `install_command()` (looked up
  through the module at call time, so tests can replace it): with `on_line=None` the child
  inherits stdout and stderr (output streams as Playwright prints it); with a callable, pipe
  stdout with stderr merged into it, call `on_line(line_without_newline)` for each line, and
  wait. When `on_start` is given, call it with the `subprocess.Popen` right after the child
  starts (the UI uses it to stop an install at shutdown, ticket 03). Return the child's exit
  code. The `subprocess` import and call carry
  `# nosec B404` / `# nosec B603 - <reason>` on the lines bandit reports, as
  `stepper/ui/runs.py` does.

In `stepper/cli.py`:
- `stepper install-browser`: a new subcommand (`quiet=True`, no project needed) whose handler
  returns `browser.install_browser()`. Add `"install-browser"` to `_COMMANDS`.
- `stepper --version`: `parser.add_argument("--version", action="version", version=...)` in
  `build_parser()`, the text `stepper <importlib.metadata.version("playwright-stepper-framework")>`,
  or `stepper unknown (not installed)` on `PackageNotFoundError`.

In `stepper/domains/web/launch.py`, `_missing_browser_build()`'s message says to run
`stepper install-browser` (and still names `BROWSER_EXECUTABLE_PATH`) instead of
`playwright install <browser>`. Update the assertion in `test_domain_preflight.py` that pins
the old text.

Delete the stray, tracked `stepper/bootstrap/pipeline.py.orig` (the brief, Decided).

## Not in this ticket

- `stepper init`'s `--browser` / `--no-browser` and the TTY offer, and init's README and
  "Next" lines: ticket 02.
- The UI's notice and button: ticket 03.
- README and docs wording: ticket 06.

## Done when

- `python3 -m pytest stepper/tests/unit/test_install_browser.py -q` passes. It covers:
  `install_command()`'s argv; `install_browser()` returns a replaced command's exit code
  (0 and a non-zero one), passes each output line to `on_line` and the child to `on_start`; with
  `BROWSER_EXECUTABLE_PATH` set to an existing file it starts nothing (the replaced command
  must not run) and returns 0; `run_cli(..., ["install-browser"])` returns the exit code;
  `run_cli(..., ["--version"])` exits 0 printing `stepper ` followed by a version.
- `python3 stepper/main.py --version` prints a line starting with `stepper `.
- `python3 -m pytest stepper/tests/unit/test_cli.py stepper/tests/unit/test_domain_preflight.py -q`
  passes, and the preflight message names `stepper install-browser`.
- `grep -rn "playwright install" stepper/domains/web/launch.py` finds nothing.
- `stepper/bootstrap/pipeline.py.orig` no longer exists.

```check
# The conductor runs this block before review.
$ python3 -m pytest stepper/tests/unit/test_install_browser.py -q
prints passed
$ python3 stepper/main.py --version
prints stepper 
$ python3 -m pytest stepper/tests/unit/test_cli.py stepper/tests/unit/test_domain_preflight.py -q
prints passed
$ grep -rn "playwright install" stepper/domains/web/launch.py
exit nonzero
$ test ! -e stepper/bootstrap/pipeline.py.orig
```

## Reference

- spec.md § Stories 2–3, § Edge cases, § Interfaces, § Decisions ("How install-browser is run",
  "--version source")
- `stepper/cli.py` (`build_parser`, `_COMMANDS`, `run_cli`), `stepper/domains/web/launch.py`
  (`browser_preflight`, `_missing_browser_build`), `stepper/ui/runs.py` (how a `# nosec` is
  written here)

## Answer
