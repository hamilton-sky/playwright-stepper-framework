# Document the UI: docs/ui.md, CLAUDE.md run commands and tree, README

Type: task
Status: resolved
Blocked by: 10
Test first: no
Level: 1
Builder: docs
Touches: docs/ui.md, CLAUDE.md, README.md

The brief asks for a new `docs/ui.md`, the CLAUDE.md run commands and the README.

- The new `docs/ui.md` (new): what the UI is; install (`pip install
  'playwright-stepper-framework[ui]'`, or from a checkout); `stepper ui`, `--open`,
  `--stop`, `--port`, `--max-parallel`, `--no-browser`, `--install-launcher`,
  `--uninstall-launcher`; where the state file lives on each platform; the security model
  (127.0.0.1 only, one-time code in the URL, the HttpOnly SameSite=Strict cookie, Host and
  Origin checks, and why: runs can execute code); the run queue and Stop; what
  `progress.jsonl` and `launch.json` are; the launcher on each platform and that the macOS
  app is unsigned; out of scope (schedules come next as `stepper-ui-schedules`).
- `CLAUDE.md`: add `stepper/ui/` to the directory tree with a one-line comment per file
  (`app.py`, `security.py`, `runs.py`, `server.py`, `launcher.py`, `templates/`,
  `static/`); add the `stepper ui` commands to "Run Commands"; add the new `docs/ui.md` to the
  docs list and to the Instruction Routing table. Every backticked path must exist:
  `test_doc_paths_exist.py` checks them.
- `README.md`: a short "The UI" section after "Commands" (or wherever the commands are
  listed) with the two commands most people need, `stepper ui` and `stepper ui
  --install-launcher`, linking the new `docs/ui.md`; add the link to the Documentation list.
- The `pyrepnix` gate in one line where CLAUDE.md lists the run commands
  (`pyrepnix check`, baseline in `.pyrepnix-baseline.json`).

## Not in this ticket

- ARCHITECTURE.md diagrams: not asked for.
- Any code change: tickets 01–10.

## Done when

- `python3 -m pytest "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[CLAUDE.md]" -q`
  passes: every backticked path in CLAUDE.md exists. (The exact node id, not `-k CLAUDE`:
  `-k` matches case-insensitively and would also select the `.claude/...` cases, among
  them the untracked feature-flow SKILL.md case that fails before this feature.)
- `python3 -c "import sys;[sys.exit(f) for f in ('docs/ui.md','CLAUDE.md','README.md') if 'stepper ui' not in open(f).read()];print('all three')"` prints `all three`.
- A reader of the new `docs/ui.md` alone can install, start, open, stop and install the launcher,
  and knows what the token protects (reviewer judges).

```check
$ python3 -m pytest "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[CLAUDE.md]" -q
prints 1 passed
$ python3 -c "import sys;[sys.exit(f) for f in ('docs/ui.md','CLAUDE.md','README.md') if 'stepper ui' not in open(f).read()];print('all three')"
prints all three
```

## Reference

- spec.md § Goal and the bar, § Interfaces, § Decisions
- `docs/job-runners.md` — the style of an existing focused doc (read-only)

## Answer

**Built**: `docs/ui.md` (new); `CLAUDE.md` (ui/ tree, docs list, routing row, `stepper ui` run commands, `pyrepnix check` line); `README.md` (Commands row, "The UI" section, Documentation row).

**Proof**:
- `python3 -m pytest "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[CLAUDE.md]" -q` printed `1 passed`.
- The `stepper ui` substring check printed `all three`.
- Reader task (reviewer judges): docs/ui.md covers install, start, open, stop, launcher per platform, and what each security layer protects. Every flag was checked against `stepper ui --help`; paths and platform folders against `server.py` and `launcher.py`.
- Also ran all of `test_doc_paths_exist.py` with the commands.md deselect: 36 passed.

**Decisions**: documented only what the code does now (for example the 2-minute code expiry, 50 queued jobs, the unsigned macOS app). Did not add `--port 8765` as a claim of behaviour beyond the flag.

**Shortcuts taken**: none.

**For later tickets**: none.
