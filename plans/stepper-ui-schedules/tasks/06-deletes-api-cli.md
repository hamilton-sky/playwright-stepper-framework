# Add delete_run, delete_screenshot and delete_flow to agent_api and `stepper delete`

Type: task
Status: resolved
Blocked by: 02, 03
Test first: yes
Level: 3
Builder: backend
Reviewer: security
Acceptance: python3 -m pytest plans/stepper-ui-schedules/acceptance/test_story_2_delete_reports_screenshots_and_flows_from_the_cli_and_agent_api.py -q
Touches: stepper/agent_api.py, stepper/cli.py, stepper/tests/unit/test_deletes.py

The brief asks for deletes of a run report, a single screenshot and a user flow, with
the same operations in agent_api so the CLI (and later MCP) can use them, and with
nothing outside the project's reports and flows reachable. This is the one place the
checks live; the UI (ticket 07) only calls these functions. Level 3: it deletes user
data and takes ids from callers.

In `stepper/agent_api.py`, beside `screenshot()`, add (answers in spec.md § Interfaces;
never raise for a refusal; `code` is `invalid`, `not_found`, `running`, `shipped` or
`in_use`):
- `delete_run(run_id)`: `_run_dir` validates the id (it must match `_RUN_ID`; that alone
  rules out `/`, `\` and `..`). Refuse when the run folder is a symlink, or its
  `resolve()` is not directly inside `_reports(root).resolve()`. Refuse `running` when
  `run_lock.is_held(run / "run.lock")` (ticket 02). Then `shutil.rmtree` the folder.
  Python's `rmtree` does not follow symlinks inside the folder; a test proves a symlink
  inside it to a file outside leaves that file alone.
- `delete_screenshot(run_id, name)`: the same run checks, the name rule `screenshot()`
  already uses (a bare file name ending `.png`), refuse a symlink, refuse `running`, then
  unlink `screenshots/<name>`. `results.json` is left as is: `read_run` already lists only
  screenshots that exist.
- `delete_flow(name)`: `_find_flow` resolves it (its error answers, `did_you_mean`
  included). Refuse `shipped` unless the flow's component (`discovery.components`) is
  `in_project` and the file's `resolve()` is inside `project.find_project().resolve()`;
  refuse a symlinked file. Refuse `in_use` when any entry in schedules.json
  (`stepper.schedules.store.load`, ticket 03) lists the flow, naming each schedule id and
  label; an unreadable schedules.json also refuses, naming it. Then unlink the file.
- `list_flows` rows gain `"own": bool` — true when the flow's component is `in_project`.

In `stepper/cli.py`: add `delete` to `_COMMANDS` and a `delete` subparser: `run RUN_ID
[RUN_ID ...]`, `screenshot RUN_ID NAME`, `flow NAME`, each with `--yes`, all
`needs_project=True`. Without `--yes`: at a terminal, ask `Delete <what>? This cannot be
undone. [y/N]` and go on only for `y`/`yes`; with no terminal, print `error: pass --yes
to delete without a prompt` and exit 1 with nothing deleted. One line per item
(`deleted <id>` or `error: <reason>`); exit 1 if any item was refused.

## Not in this ticket

- The UI's delete buttons, confirmation page and routes: ticket 07.
- Removing a schedule: `remove_schedule` is the schedule work (ticket 03's store, used
  by the schedule API).

## Done when

- `python3 -m pytest stepper/tests/unit/test_deletes.py -q` passes, with a temp
  `STEPPER_HOME`: a run folder is removed with its screenshots, logs and videos; a held
  `run.lock` refuses with `code == "running"`; bad ids (`../x`, an absolute path, a name
  not matching the run pattern) and screenshot names (one starting with two dots and a slash, one holding a slash, one ending
  `.txt`)
  are refused with nothing deleted; a symlinked run folder, a symlinked screenshot and a
  symlinked project flow are refused; a symlink inside a run folder pointing outside
  leaves its target; a shipped flow (`db_smoke`) is refused `shipped`; a project flow
  used by a schedule is refused `in_use` naming it; an unused project flow is removed
  and `list_flows` stops listing it; `list_flows` marks it `own` before.
- The CLI cases: `--yes` deletes; no `--yes` and no terminal exits 1 and deletes
  nothing; a multi-id `delete run` with one refused id deletes the rest and exits 1.
- All existing tests still pass, and `pyrepnix check` prints `0 new`.

```check
$ python3 -m pytest stepper/tests/unit/test_deletes.py -q
prints passed
$ pyrepnix check
prints 0 new
```

## Reference

- spec.md § Stories (Story 2), § Interfaces, § Edge cases
- stepper/agent_api.py (`_run_dir`, `_reports`, `screenshot`, `_find_flow`, `list_flows`);
  stepper/bootstrap/discovery.py (`Component.in_project`); stepper/bootstrap/project.py

## Answer

**Built**: `stepper/agent_api.py` (`delete_run`, `delete_screenshot`, `delete_flow`, helpers `_delete_run_dir`, `_refused`, `_is_own`; `list_flows` rows gain `own`); `stepper/cli.py` (`delete` in `_COMMANDS`, `delete run|screenshot|flow` with `--yes`, `needs_project=True`); `stepper/tests/unit/test_deletes.py` (63 tests; failing-test commit b49e5d4 came first, all failed for missing functions/command).

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_deletes.py -q`: 63 passed (run folder with screenshots/logs/videos removed; held lock gives `running`; bad ids and screenshot names refused; symlinked run folder, reports folder, screenshot, screenshots folder and project flow refused; symlinks inside a run leave their targets; `db_smoke` is `shipped`; a used flow is `in_use` naming ids and labels; unreadable schedules.json refuses; an unused flow goes and leaves `list_flows`; `own` true before; CLI `--yes`, no `--yes` and no terminal exits 1, prompt y/yes/n, multi-id with one refusal exits 1).
- Acceptance story 2: `python3 -m pytest plans/stepper-ui-schedules/acceptance/test_story_2*.py -q`: 37 passed.
- Touched modules' tests (test_cli, test_schedule_api, test_schedule_cli, test_ui_pages, test_project_folder, test_run_tools, test_flow_building): 283 passed together with test_deletes; 1455 passed in a doc/layer/packaging/book/param/failure/cli subset. Whole suite: left to the conductor's gate.
- `pyrepnix check`: healthy, 60 findings (0 new, 60 in baseline, 3 resolved). `compileall` and `validate` exit 0.

**Decisions**:
- Ids and names are checked with `fullmatch` (the older `_NAME`/`_RUN_ID` use `match` with `$`, which lets a trailing newline through); `_find_flow` is only reached after that.
- A reports folder that is itself a symlink is refused (a plain resolve-inside check passes it, because both sides resolve to the same place).
- Codes: `not_found` also for no project; `invalid` for symlink refusals and for an OS error while deleting (the spec lists no code for those); an ambiguous flow name is `invalid`. A symlinked project flow is code `shipped` with its own message.
- A declined prompt prints `Nothing deleted.` and exits 0; no terminal and no `--yes` exits 1.
- Errors name the offending value (`'nope'`), so a multi-id run shows which id failed.

**Shortcuts taken**: none. Limit: a run could start writing between the lock check and `rmtree` (a new run makes a new folder, so only a crash-restart in the same folder could race); the lock is advisory like the rest of the feature.

**For later tickets**: ticket 07 calls the three functions and maps `code` to status (`running`/`in_use` 409, `shipped` 403, `invalid` 400, `not_found` 404). The functions take `stepper_root` like the others; `delete_flow` treats every flow as shipped when it is not the package root. Docs (README, ARCHITECTURE, CLAUDE.md function lists) are outside Touches and were not updated.
