# Make `stepper init` write the hello_stepper example and a README that names it

Type: task
Status: resolved
Blocked by: —
Test first: yes
Level: 3
Story: first-run
Builder: backend
Touches: stepper/bootstrap/starter.py, stepper/bootstrap/project.py, stepper/tests/unit/test_init_example.py

A new project today has nothing that shows a browser doing something, and its README tells
the user to run `sd_happy_path`, which the wheel does not ship. This ticket gives every new
project a flow that passes in the first minute (spec.md § Story 1, § Decisions "How the
example flow names its page", "Where the example's text lives"). Level 3: `init_project` runs
on existing user project folders, including the no-project path `stepper run` takes
(`_ensure_project` in `stepper/cli.py` already calls `init_project`, so it gets the example
with no change there), and its promise is that it never overwrites a file the user has.

Add `stepper/bootstrap/starter.py` (new, standard library only):
- `HELLO_HTML`: a small self-contained page (no network, no external script or style): a
  heading, a text input labelled "Your name" (`id="name"`), a button "Say hello"
  (`id="greet"`, `type="button"`) and an empty `<p id="greeting" role="status">` that the
  button fills with `Hello, <name>!` through an inline `onclick`.
- `hello_flow(page_url: str) -> dict`: the flow in spec.md § Interfaces, with
  `variables.page_url` set to `page_url`. It must validate with no issues.

In `stepper/bootstrap/project.py`, `init_project()` also writes, never overwriting either:
- `examples/hello.html` (new in the project) from `HELLO_HTML`, and
- `domains/web/workflows/hello_stepper.json` (new in the project) from
  `hello_flow((folder / "examples" / "hello.html").as_uri())` (pretty-printed JSON),
  adding the new `examples/hello.html` and `domains/web/workflows/hello_stepper.json` to `made`, and
  creating the folders they need.

Rewrite `_README` in `project.py`: add the `examples/` and `domains/web/workflows/` rows;
replace the command block with `stepper run hello_stepper`, `stepper list`, `stepper ui`,
`stepper install-browser` (and keep `stepper runs`, `stepper mcp`); add one sentence saying
that `hello_stepper.json`'s `page_url` holds this folder's path, so a moved folder needs it
edited (or the two files deleted and `stepper init` run again). No mention of
`sd_happy_path` or `playwright install`.

Write each file only when the path does not exist (`Path.exists()`, as `init_project`
does for `.env` today); never open an existing file for writing. A folder `examples` or
`domains/web/workflows` that the user already made is used as it is.

Checked while planning: with the two files added by `init_project` (a scratch copy), the
whole unit suite still passes (`3154 passed, 1 skipped, 1 deselected`), so no existing test
pins the old list of made files.

## Not in this ticket

- `stepper init`'s `--browser` / `--no-browser`, the TTY offer, init's "Next" lines and
  `_EPILOG` (all in `stepper/cli.py`): ticket 08.
- The `install-browser` command itself and the preflight message: ticket 01.
- The UI notice: ticket 03.
- The repository README and docs: ticket 06.
- Making the shipped demo sites installable into a project: out of scope (brief).

## Done when

- `python3 -m pytest stepper/tests/unit/test_init_example.py -q` passes. The new tests cover:
  both files written and listed in `made`; `page_url` equals
  `(folder/"examples"/"hello.html").as_uri()` (also for a folder name with a space); the flow
  validates with no issues (`agent_api.validate_flow` or `PlanValidator`); a second
  `init_project` makes nothing; an edited `hello_stepper.json` and an edited `hello.html` are
  left byte for byte as they were; a project that already has `domains/` (a 0.1.2 project)
  gets the two files added; the README holds `stepper run hello_stepper` and
  `stepper install-browser` and neither `sd_happy_path` nor `playwright install`.
- In a fresh project under `/tmp` made by `init_project`, `STEPPER_HOME=<it> python3
  stepper/main.py list` shows `hello_stepper`, and with
  `BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium`, `python3 stepper/main.py run
  hello_stepper` reports `5/5 passed`.
- All existing tests still pass.

```check
# The conductor runs this block before review.
$ python3 -m pytest stepper/tests/unit/test_init_example.py -q
prints passed
$ bash -c 'd=$(mktemp -d) && python3 -c "import sys; from stepper.bootstrap import project; project.init_project(sys.argv[1])" "$d/p" && STEPPER_HOME="$d/p" python3 stepper/main.py list'
prints hello_stepper
$ bash -c 'd=$(mktemp -d) && python3 -c "import sys; from stepper.bootstrap import project; project.init_project(sys.argv[1])" "$d/p" && STEPPER_HOME="$d/p" BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium python3 stepper/main.py run hello_stepper 2>&1'
prints 5/5 passed
needs a chromium binary at /opt/pw-browsers/chromium
```

## Reference

- spec.md § Stories 1–2, § Edge cases, § Interfaces (the example flow), § Decisions
- `stepper/bootstrap/project.py` (`init_project`, `_README`),
  `stepper/bootstrap/discovery.py` (`_scan`, `site_of`; read only), `stepper/cli.py`
  (`_ensure_project`; read only)

## Answer

**Built**: `stepper/bootstrap/starter.py` (new: `HELLO_HTML`, `hello_flow`); `stepper/bootstrap/project.py` (`init_project` writes `examples/hello.html` and `domains/web/workflows/hello_stepper.json` when absent and lists them in `made`; `_README` rewritten; `import json` added); `stepper/tests/unit/test_init_example.py` (new, committed first as `40e75bd`).

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_init_example.py -q`: `11 passed` (it failed first on the missing `starter` import).
- Fresh project from `init_project` under a tmp dir: `STEPPER_HOME=<it> python3 stepper/main.py list` printed `hello_stepper    5 steps   Hello Stepper`; with `BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium`, `run hello_stepper` printed `Result: 5/5 passed  (0 failed)`.
- Existing tests: whole unit suite run once with the one known deselect: all passed, and `test_project_folder.py` alone: passes (it still pins init's "playwright install chromium" "Next" text, which is ticket 08's). `pyrepnix check --changed origin/main`: `0 findings (0 new, 0 in baseline)`.

**Decisions**: the flow JSON is written with `indent=2` and a trailing newline. `starter` is imported inside `init_project` to keep project.py's import list as it was. Both files are written only when `Path.exists()` is false; folders are made with `mkdir(parents=True, exist_ok=True)`.

**Shortcuts taken**: none.

**For later tickets**: ticket 08 changes init's "Next" text and `test_project_folder.py:198`, which still say `playwright install chromium`. The README table row for `domains/web/workflows/` is new; ticket 06 docs can name the same layout.

Handoff: every `init_project` call (including `_ensure_project`) now adds the example page and flow without overwriting; `stepper run hello_stepper` passes 5/5 where a browser is available. Init's flags, prompt and "Next" lines are ticket 08.
