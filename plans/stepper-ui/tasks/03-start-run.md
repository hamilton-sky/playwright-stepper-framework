# Add a non-blocking start_run and find_run to agent_api

Type: task
Status: open
Blocked by: 02
Test first: yes
Level: 3
Touches: stepper/agent_api.py, stepper/tests/unit/test_start_run.py

The UI must start several runs and keep serving pages while they go. `run_flow()` blocks
in `subprocess.run()` until the run ends and finds the run folder by diffing the reports
folder by flow name, which cannot tell two runs of the same flow apart. The brief says the
UI runs only through `stepper/agent_api.py`, so the non-blocking start lives here.

- Split `_run_flow_process()` so the part that validates the arguments and builds `cmd` and
  `child_env` (the `--vars`/`--heal`/`--no-heal-cache`/`--viewport`/`--show` flags, the
  `STEPPER_HOME` and `PYTHONPATH` setup, the `_ENV_KEY`/`_ENV_DENIED` checks,
  `PYTHONIOENCODING`) is one helper that both `run_flow` and `start_run` call. `run_flow`'s
  answers do not change.
- `start_run(name, variables=None, *, heal=0, viewport=None, show=False, heal_cache=True,
  env=None, allow_domains=None, stepper_root=None) -> dict`: finds the saved flow with
  `_find_flow` (no unsaved `flow=` here), applies `allow_domains` as `run_flow` does,
  generates `tag = uuid.uuid4().hex`, sets `STEPPER_RUN_TAG=tag` in the child's environment
  (ticket 02's `launch.json`), and starts the child with `subprocess.Popen` without waiting.
  The child's stdout and stderr go to a temporary file (`tempfile.mkstemp`, prefix
  `stepper-run-`), never to a pipe nobody reads. On POSIX pass `start_new_session=True` (the
  child calls `setsid()` and leads a process group whose id is its pid); on Windows
  `creationflags=subprocess.CREATE_NEW_PROCESS_GROUP`, so a later Stop can end the run's
  whole process tree (map.md § Decisions so far, with sources). It answers `{"started": True, "flow", "tag", "process",
  "output_path"}`, or `{"started": False, "error", ...}` with the same refusals `run_flow`
  gives (unknown flow with `did_you_mean`, denied env key, bad variables, bad heal, a
  refused domain).
- `find_run(name, tag, *, stepper_root=None) -> str | None`: the newest run folder labelled
  `name` whose `launch.json` holds `tag`, else None. It reads only folders named for that
  flow.
- Docstrings in the style of the module; add both names to the module's list of tools if it
  has one.

Tests go in a new file, `stepper/tests/unit/test_start_run.py` (new), with no string
literal starting `/tmp` (bandit B108 is MEDIUM and would be a new finding). They start real
`noop_smoke` runs with `STEPPER_HOME` pointed at a project made with
`stepper.bootstrap.project.init_project(tmp_path)`, so no report lands in the checkout.

## Not in this ticket

- The queue, max-parallel and Stop: ticket 07 (the new `stepper/ui/runs.py`) uses `process` to
  stop a run.
- Exposing `start_run` over MCP: not asked for; MCP keeps the blocking `run_flow`.

## Done when

- `python3 -m pytest stepper/tests/unit/test_start_run.py -q` passes, showing that
  `start_run("noop_smoke")` returns within a second with a live `process`; after
  `process.wait()`, `find_run("noop_smoke", tag)` names a run whose `read_run` status is
  `passed`.
- In the same file: two `start_run("noop_smoke")` calls at once each find their own run
  id, and the two differ; `start_run("nope_nope")`, `env={"PATH": "/nowhere"}`, `heal=9` and
  `allow_domains=["db"]` each answer `started: False` with no process.
- All existing tests still pass: `python3 -m pytest stepper/tests/unit/test_run_tools.py stepper/tests/unit/test_job_mode.py -q`.
- `pyrepnix check` exits 0 and prints `0 new`. Every severity counts (spec.md § Decisions,
  "Every severity counts"): the new `subprocess.Popen(...)` is a LOW B603 and needs
  `# nosec B603 - <reason>` on its line; a moved line that already carries ticket 02's
  `# nosec` stays clean. Tests make no `/tmp` literal (B108) and no token literal (B105).

```check
$ python3 -m pytest stepper/tests/unit/test_start_run.py -q
prints passed
$ python3 -m pytest stepper/tests/unit/test_run_tools.py stepper/tests/unit/test_job_mode.py -q
prints passed
$ pyrepnix --no-color check
prints 0 new
```

## Reference

- spec.md § Interfaces (`stepper/agent_api.py`); § Decisions ("How a started run finds its folder")
- `stepper/mcp_server.py` and `stepper/tests/unit/test_job_mode.py` — the other callers of `run_flow` (read-only)

## Answer
