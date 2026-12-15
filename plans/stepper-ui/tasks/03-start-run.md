# Add a non-blocking start_run and find_run to agent_api

Type: task
Status: resolved
Blocked by: 02
Test first: yes
Level: 3
Touches: stepper/agent_api.py, stepper/tests/unit/test_start_run.py, stepper/engine/reporter/run_report_manager.py, stepper/tests/unit/test_run_report_manager.py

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

**Built**: `stepper/agent_api.py` (new `_run_command` helper returning `((cmd, child_env, cwd), None)` or `(None, {"error"})`, used by `_run_flow_process` and the new `start_run`; new `find_run`; both names added to the module's tool list); `stepper/tests/unit/test_start_run.py` (new, committed alone first as the failing test).

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_start_run.py -q` -> 8 passed. `start_run("noop_smoke")` returns in under a second (asserted) with a Popen; after `process.wait()`, `find_run` names a run whose `read_run` status is `passed`.
- Same file: two concurrent starts have different tags and find two different run ids; `nope_nope`, `env={"PATH": "/nowhere"}`, `variables=["x"]`, `heal=9`, `allow_domains=["db"]` each give `started: False` with no `process` key.
- `python3 -m pytest stepper/tests/unit/test_run_tools.py stepper/tests/unit/test_job_mode.py -q` -> 46 passed.
- `pyrepnix --no-color check` -> `0 new, 60 in baseline, 3 resolved`, exit 0. `python3 -m compileall -q stepper poms` exit 0.
- The whole Test command: left to the conductor's gate.

**Decisions**: the helper takes `target` (what goes after `run`) and returns the refusal without `ran`/`started`, so each caller adds its own key and the messages stay as they were. It also returns `cwd`, which the ticket did not name. `find_run` skips a folder whose `launch.json` is missing or malformed. `start_run` checks the domain allowlist before the other refusals, as `run_flow` does. Child stdin is `DEVNULL`; the output file is `stepper-run-*.log` in the temp dir and the caller removes it.

**Shortcuts taken**: none.

**For later tickets**: ticket 07 owns deleting `output_path` and ending the process group (`os.killpg(proc.pid, ...)` on POSIX). `start_run` is not on MCP.

## Review findings (round 1, gate (quick))

gate: output in /home/claude/playwright-stepper-framework/.feature-flow/state/gate-stepper-ui.log
gate: attempt output in /home/claude/playwright-stepper-framework/.feature-flow/state/gate-attempts/gate-stepper-ui.log.d/tmp_k9rlot0.log
gate: Build: python3 -m compileall -q stepper poms
gate: Quick: python3 -m pytest -q stepper/tests/unit/test_start_run.py
gate: Quick failed after 1m02s. the last lines of its output:
.F......                                                                 [100%]
=================================== FAILURES ===================================
_______________ test_two_runs_at_once_each_find_their_own_folder _______________

home = PosixPath('/tmp/pytest-of-root/pytest-64/test_two_runs_at_once_each_fin0/proj')

    def test_two_runs_at_once_each_find_their_own_folder(home):
        first = agent_api.start_run("noop_smoke")
        second = agent_api.start_run("noop_smoke")
        for got in (first, second):
            got["process"].wait(timeout=120)
            Path(got["output_path"]).unlink()
        assert first["tag"] != second["tag"]
        one, two = _find("noop_smoke", first["tag"]), _find("noop_smoke", second["tag"])
>       assert one and two and one != two
E       AssertionError: assert ('2026-12-15_05-24-50_noop_smoke_001' and None)

stepper/tests/unit/test_start_run.py:62: AssertionError
=========================== short test summary info ============================
FAILED stepper/tests/unit/test_start_run.py::test_two_runs_at_once_each_find_their_own_folder
1 failed, 7 passed in 61.25s (0:01:01)

## Attempt note (round 2)

Reproduced: `python3 -m pytest -q stepper/tests/unit/test_start_run.py` fails about 1 run in 3 in
`test_two_runs_at_once_each_find_their_own_folder` (second tag never found, 60 s wait); the other 7 pass.

Cause, found by reading, not in `start_run`/`find_run`: `RunReportManager.create_test_report_dir`
(`stepper/engine/reporter/run_report_manager.py`) picks the next free `_NNN` with an
`exists()` check and then `mkdir(exist_ok=True)`. Two children of the same flow starting in the
same second both see `_001` free, both take it, and the second `launch.json` write
(`stepper/engine/reporter/run_report_reporter.py`) overwrites the first's tag. So one tag has no
folder. This is the very case the ticket's second Done when bullet requires (two concurrent starts
each finding their own run), and the only fix is an atomic claim of the folder (`mkdir` without
`exist_ok` for the run directory, retry with the next number on `FileExistsError`) in
`run_report_manager.py`. That file is outside `Touches:` (`stepper/agent_api.py`,
`stepper/tests/unit/test_start_run.py`), and nothing inside `start_run` can avoid the race without
making it wait for the child (breaking "returns within a second"). I changed no code this round.

Options: (1) widen `Touches:` to `stepper/engine/reporter/run_report_manager.py` (small atomic-mkdir
fix; may need a unit test for it); (2) a new ticket for that fix, ticket 03 blocked on it;
(3) accept the race and weaken the test (not acceptable to me: that is weakening the check).

## Ask: architect

Which of the options above? The race is an engine-level bug, a same-second run-folder collision in
`create_test_report_dir`, that the new concurrent-start requirement exposes.

## Consulted (architect)

**Question:**

Which of the options above? The race is an engine-level bug, a same-second run-folder collision in
`create_test_report_dir`, that the new concurrent-start requirement exposes.

**Answer:**

I couldn't see the options the question calls "above". They are only in the ticket's `## Answer`, which I may not read. So this is my decision on its own terms, not a pick by letter.

**Fix the race inside ticket 03, at its source: make the folder claim in `RunReportManager.create_test_report_dir` atomic.** Do not work around it in `start_run` or `find_run`. That means no stagger, no sleep, no retry, and no tag folded into the folder name. Do not defer it to ticket 07 or to a follow-up either.

What to do now:
1. Change `stepper/engine/reporter/run_report_manager.py`. Inside the `while` loop, create the run folder itself with `self.current_test_dir.mkdir(parents=True, exist_ok=False)` and take the folder only if that call succeeds. On `FileExistsError`, add one to `run_num` and try the next number. This replaces the current `exists()` check followed by a later `mkdir(exist_ok=True)`, which leaves a gap between the check and the create.
   - Keep the existing cap at 999: at that point fall back to `exist_ok=True`, as the code does today.
   - Leave the subfolders (`screenshots`, `videos`, `logs`, `attachments`) on `exist_ok=True`, created after the claim.
   - The public signature, the folder-name format and the behaviour for one process stay the same.
2. Add a deterministic test to `stepper/tests/unit/test_run_report_manager.py` that simulates losing the race. Patch `Path.exists` to return False, or pre-create the `_001` folder after the name is computed. Then assert that a second manager gets `_002` and not the same folder. The existing `test_two_runs_in_one_second_get_two_folders` in `test_run_tools.py` must still pass.
3. Keep the ticket's own concurrent `start_run` test as the end-to-end proof. It should now pass every time rather than by timing.
4. In your report, say that `Touches:` grew by these two files and why. This is a file-boundary change made to deliver what the spec promises, not new scope. Run `python3 -m pytest stepper/tests/unit/test_run_report_manager.py stepper/tests/unit/test_run_tools.py -q` along with the ticket's checks, and `pyrepnix check` must still print `0 new`.

## Answer (round 3)

**Built**: `stepper/engine/reporter/run_report_manager.py`: `create_test_report_dir` now claims the run folder with `mkdir(exist_ok=False)` and takes the next number on `FileExistsError` (cap 999 keeps `exist_ok=True`; subfolders created after the claim). `stepper/tests/unit/test_run_report_manager.py`: new deterministic test (frozen clock, `Path.exists` patched False) committed alone first and seen failing. Round 1 code (`stepper/agent_api.py`, `test_start_run.py`) unchanged.

**Touches grew** by `stepper/engine/reporter/run_report_manager.py` and `stepper/tests/unit/test_run_report_manager.py`, per the architect's answer: the same-second folder collision is an engine race the concurrent-start requirement exposes; this is a file-boundary change, not new scope.

**Review fixes**: the gate failure (`test_two_runs_at_once_each_find_their_own_folder`, second tag unfound) was the atomic-claim race above; fixed at its source.

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_start_run.py -q` run three times -> 8 passed each (was failing about 1 in 3).
- `python3 -m pytest stepper/tests/unit/test_run_report_manager.py stepper/tests/unit/test_run_tools.py stepper/tests/unit/test_job_mode.py -q` -> 75 passed.
- `pyrepnix --no-color check` -> `0 new, 60 in baseline, 3 resolved`. `compileall` exit 0.
- Whole Test command: left to the conductor's gate.

**Shortcuts taken**: none.

**For later tickets**: none.

## Review findings (round 2, footprint check)

the build changed paths outside the ticket's `Touches:` line (stepper/agent_api.py stepper/tests/unit/test_start_run.py): stepper/engine/reporter/run_report_manager.py, stepper/tests/unit/test_run_report_manager.py. tickets run side by side because their Touches do not overlap, so change only what Touches names. if the ticket cannot be done inside it, say so in the Answer and stop: the plan has to change, not the footprint. one file the ticket truly needs (a test that pins the old behaviour, a generator) may be named in the Answer as `Extra file: <path> - <why>`, when it is the only one

## Answer (round 4)

The code was already built in rounds 1 to 3 (commits 5b78b63, 700bb1f). The plan repair put `stepper/engine/reporter/run_report_manager.py` and `stepper/tests/unit/test_run_report_manager.py` into `Touches:`, so the footprint finding no longer applies. This round changed no code; I re-proved every Done when.

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_start_run.py -q` -> 8 passed in 1.02s.
- `python3 -m pytest stepper/tests/unit/test_run_tools.py stepper/tests/unit/test_job_mode.py stepper/tests/unit/test_run_report_manager.py -q` -> 75 passed.
- `pyrepnix --no-color check` -> `0 new, 60 in baseline, 3 resolved`, exit 0. `python3 -m compileall -q stepper poms` exit 0.
- Whole Test command: left to the conductor's gate.

**Review fixes**: round 2 finding (footprint) is answered by the repaired `Touches:`; no `Extra file` needed.

**Shortcuts taken**: none.

**For later tickets**: none.
