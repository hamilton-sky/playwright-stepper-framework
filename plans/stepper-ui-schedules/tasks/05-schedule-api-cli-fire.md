# Add the schedule operations to agent_api and `stepper schedule`, with fire and run-now

Type: task
Status: resolved
Blocked by: 03, 04
Test first: yes
Level: 3
Story: schedules
Builder: backend
Acceptance: python3 -m pytest plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py -q
Touches: stepper/schedules/fire.py, stepper/agent_api.py, stepper/cli.py, stepper/tests/unit/test_schedule_api.py, stepper/tests/unit/test_schedule_cli.py, stepper/schedules/os_jobs.py, stepper/tests/unit/test_schedule_os_jobs.py

This joins ticket 03's store and ticket 04's backends into the operations the CLI, the
UI (ticket 08) and agents call, and adds the entry point the OS job runs.

In `stepper/agent_api.py`, after the runs section, add the schedule functions with the
signatures and answers in spec.md § Interfaces: `list_schedules`, `add_schedule`,
`update_schedule`, `remove_schedule`, `pause_schedule`, `resume_schedule`,
`run_schedule`. Each takes keyword-only `stepper_root`, never raises for a refusal, and
answers `NoProject` and `ScheduleFileError` as an `error`.
- add/update: validate through the store; each flow must resolve with `_find_flow`
  (its error, `did_you_mean` included, is the answer). Order for add: save the entry
  through `store.edit`, then `os_jobs.backend_for().install`; if install raises, remove
  the entry again and answer the `JobError` message. Update installs the new job
  (replacing the old one) only when the entry is not paused. Nothing half-made remains.
- remove: uninstall first; if that raises, keep the entry and answer the error naming
  the job, so the user can retry. Also remove `schedules/<id>.last.json`; keep the log.
- pause: uninstall, then `paused: true`. resume: install, then `paused: false`.
- list: each entry plus `next_run` (ISO, from `store.next_run(entry, datetime.now())`),
  `last` (`store.read_last`) and `job` (`backend` and `path`).
- run_schedule: what `stepper/schedules/fire.py` (new) does: for each flow in order,
  `run_flow(flow, timeout_s=3600, stepper_root=...)`; a flow that no longer resolves or
  did not start is `{"flow", "status": "failed", "error"}` and the next flow still runs;
  the overall status is `failed` if any run is not `passed` or `healed`. It writes the
  result with `store.write_last` and answers `{"ran": True, "status", "runs"}`.

In `stepper/cli.py`: add `schedule` to `_COMMANDS` and a
`schedule` subparser with `list [--json]`, `add`, `remove`, `pause`, `resume`, `run-now`
and `fire`, exactly as spec.md § Interfaces, all `needs_project=True`. `add` maps
`--daily`, `--weekly DAYS --at`, `--every N [--at]` onto `kind` (argparse refuses two
kinds at once, exit 2). Output and exit codes as spec.md Story 1: a refusal prints
`error: ...` and exits 1; `run-now` and `fire` print one line per flow (`<flow>
<run_id> <status>`) and exit 1 unless every run passed. `fire` for a paused schedule
prints `schedule <id> is paused; nothing ran` to stdout and exits 0; for an unknown id it
prints `error: no schedule '<id>'; remove its OS job with ...` naming the backend to
stderr and exits 1. `fire` writes no log file itself: the OS job's redirect (ticket 04)
appends its stdout and stderr to `schedules/<id>.log`, so writing there too would print
every line twice.
`fire` is listed in `--help` as run by the OS scheduler. Add two examples to `_EPILOG`.

**Repair: the cron line's quoting (ticket 04's files).** The po ruled (decisions.md, the
05 Ask, item 3: CODE WRONG) that spec.md § Happy path writes the cron line with every
path single-quoted: `cd '<project>' && STEPPER_HOME='<project>' ... >> '<project>/schedules/<id>.log' 2>&1`.
In `stepper/schedules/os_jobs.py`, `CronBackend._line` uses `shlex.quote`, which leaves a
safe path bare. Change it to always single-quote the cwd, every env value (`STEPPER_HOME`,
`PYTHONPATH`) and the log path, writing a `'` inside a value as `'\''`; a small helper next
to `_line` is enough, nothing else in os_jobs.py changes. Then update the two tests in
`stepper/tests/unit/test_schedule_os_jobs.py` that pin the bare form
(`test_cron_daily_weekly_every`: `STEPPER_HOME=<project>`; `test_cron_checkout_sets_pythonpath`:
`PYTHONPATH=<root> `) to expect the quoted form, and add one test that a project path
containing `'` comes out as `'\''` inside the quotes. Write those test changes first, failing.
The other two story-1 failures (the `DATE_TIME` braces and the fake schtasks `echo`) are
TEST WRONG by the same ruling: the tester fixes them after every ticket resolves; do not
work around them here.

## Not in this ticket

- The Schedules page and its routes: ticket 08.
- Deletes, `stepper delete` and the schedule check in `delete_flow`: the deletes ticket
  (it reads schedules.json through ticket 03's store, not through this one).
- MCP tools: a later round, by the user's decision (spec.md § Decisions, "MCP").

## Done when

- `python3 -m pytest stepper/tests/unit/test_schedule_api.py stepper/tests/unit/test_schedule_cli.py -q`
  passes, with a temp `STEPPER_HOME`, a temp `HOME` and a fake `crontab` on `PATH`,
  covering: add writes schedules.json and the crontab line; an unknown flow, a bad time
  and a second kind are refused with nothing written; a failing install leaves no entry;
  pause removes the line and keeps the entry, resume restores it; remove removes both;
  a failing uninstall keeps the entry; run-now of a `db_smoke` schedule makes a report
  under `reports/` and writes the last result; fire on a paused schedule runs nothing,
  prints `schedule <id> is paused; nothing ran` and exits 0; fire on an unknown id
  prints `error: no schedule '<id>'` on stderr and exits 1.
- `python3 -m stepper schedule --help` lists `list`, `add`, `remove`, `pause`, `resume`,
  `run-now` and `fire`.
- `python3 -m pytest stepper/tests/unit/test_schedule_os_jobs.py -q` passes, with the cron
  line's cwd, `STEPPER_HOME`, `PYTHONPATH` and log path always single-quoted and a `'` in a
  path written as `'\''`; `test_cron_line_runs_fire_in_the_project_and_logs_to_the_schedule_log`
  in the story-1 acceptance file passes.
- All existing tests still pass, and `pyrepnix check` prints `0 new`.

```check
$ python3 -m pytest stepper/tests/unit/test_schedule_api.py stepper/tests/unit/test_schedule_cli.py -q
prints passed
$ python3 -m stepper schedule --help
prints run-now
$ python3 -m pytest stepper/tests/unit/test_schedule_os_jobs.py -q
prints passed
$ python3 -m pytest plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py -q -k test_cron_line_runs_fire_in_the_project
prints passed
$ pyrepnix check
prints 0 new
```

## Reference

- spec.md § Stories (Story 1), § Interfaces, § Edge cases, § Happy path
- stepper/agent_api.py (`_find_flow`, `run_flow`, `list_runs` for the shape of answers);
  stepper/cli.py (`cmd_runs`, `_ensure_project`, `needs_project`)

## Answer

**Built**: `stepper/schedules/fire.py` (new: `run`, `overall`, `job_info`, `job_hint`, `project_folder`);
`stepper/agent_api.py` (schedules section at the end: `list_schedules`, `add_schedule`,
`update_schedule`, `remove_schedule`, `pause_schedule`, `resume_schedule`, `run_schedule`);
`stepper/cli.py` (`schedule` in `_COMMANDS`, `schedule list|add|remove|pause|resume|run-now|fire`,
two `_EPILOG` examples); tests `stepper/tests/unit/test_schedule_api.py` and `test_schedule_cli.py`
(41 tests; fake `crontab` on PATH, temp HOME and STEPPER_HOME). Test-first commit
`test(stepper-ui-schedules): 05 failing test` came before the code.

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_schedule_api.py stepper/tests/unit/test_schedule_cli.py -q` -> `41 passed`.
- `python3 -m stepper schedule --help` lists list, add, remove, pause, resume, run-now, fire (grep -c run-now printed 1).
- `pyrepnix check` -> `0 new, 60 in baseline, 3 resolved`.
- Existing tests I touch (test_cli, test_schedule_store, test_schedule_os_jobs, test_job_mode,
  test_layer_contract, test_brightsky_cli, test_flow_building, test_run_tools, test_heal_success_criteria):
  all passed. The whole Test command: left to the conductor's gate.
- Acceptance story 1 + interfaces: 62 passed, 4 failed, none from this ticket's code (see For later tickets).

**Decisions**:
- The `--every` message ("--every must be one of ...") is the CLI's; the API says `every_hours must be one of ...`.
- API `days` is sorted into week order and de-duplicated before the store sees it, so `wed,mon` works.
- `fire.run` is shared: `run_schedule` calls it with `scheduled=False`, the CLI `fire` with `scheduled=True`
  (paused -> runs nothing; unknown id -> error with the removal hint for the backend).
- A flow's row is `failed` when its status passed/healed but the child timed out or exited non-zero.
- Remove skips the uninstall for a paused schedule (its job is already gone; `schtasks /Delete` would fail on it).
- `list_schedules` `job` is None for a paused schedule.
- `pause`/`resume` answers on error carry `"paused": null`.

**Shortcuts taken**: `fire.job_info` reads the backends' private `_plist` / `_files` to name the job path;
it breaks if ticket 04's backends rename them, and a public `describe` on the backends would be the upgrade.
`run_flow` answers are per flow, so a long schedule blocks on each flow up to 3600 s with no cancel.

**For later tickets**:
- Acceptance failures, all in the acceptance files or ticket 04's output, which I may not change:
  (a) `DATE_TIME.format(t=...)` in test_story_1 raises IndexError because the regex holds `{4}` (a test bug; hits
  `test_add_daily_prints_id_next_run_and_job` and `test_list_prints_one_line_per_schedule`);
  (b) `test_cron_line_runs_fire_in_the_project...` expects `cd '<project>'` quoted, but ticket 04's cron line uses
  `shlex.quote`, which leaves a safe path unquoted; (c) `test_windows_task_...` reads the fake schtasks' `echo "$@"`,
  which dash expands `\1` in `\Stepper\<id>` when the id starts with a digit, so it passes or fails by id.
- Ticket 08 (UI) can call the agent_api functions; their answers carry `error` on any refusal, `did_you_mean` for flows.
- agent_api imports `stepper.schedules.fire` lazily (fire imports agent_api lazily too), no cycle.


**Review fixes (round 1, acceptance)**: no code change. The po ruled (decisions.md): items 1 and 2 (DATE_TIME `.format` braces, fake schtasks `echo`) are TEST WRONG, for the tester; item 3 (cron line always single-quoted) is CODE WRONG in ticket 04's `os_jobs.py`, which needs a fix ticket. Re-run now: 41 unit tests passed, `pyrepnix check` 0 new, acceptance story 1: 4 failed, 31 passed, all four are those rulings. Not worked around.

## Review findings (round 1, acceptance tests)

the acceptance tests this ticket's `Acceptance:` line maps to it fail: `python3 -m pytest plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py -q`. the tester wrote them from spec.md, so make them pass; you cannot change them. if one asks for something spec.md does not say, add `## Ask: po` naming the test and the spec line, and stop. the last lines:

        cli(env, "schedule", "pause", b)
        p = cli(env, "schedule", "list")
        assert p.returncode == 0, p.out
        lines = {sid: [l for l in p.stdout.splitlines() if sid in l] for sid in (a, b)}
        assert len(lines[a]) == 1 and len(lines[b]) == 1, p.out
        assert "09:00" in lines[a][0] and "db_smoke" in lines[a][0]
>       assert re.search(DATE_TIME.format(t="09:00"), lines[a][0])
                         ^^^^^^^^^^^^^^^^^^^^^^^^^^^
E       IndexError: Replacement index 4 out of range for positional args tuple

plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py:168: IndexError
__________ test_windows_task_is_registered_from_xml_and_a_cmd_wrapper __________

env = namespace(tmp=PosixPath('/tmp/pytest-of-root/pytest-404/test_windows_task_is_registere0'), home=PosixPath('/tmp/pytest...dules.json'), schedules_dir=PosixPath('/tmp/pytest-of-root/pytest-404/test_windows_task_is_registere0/proj/schedules'))

    def test_windows_task_is_registered_from_xml_and_a_cmd_wrapper(env):
        p = cli(env, "schedule", "add", "--flow", "db_smoke", "--every", "6", "--at", "00:15",
                shim_system="Windows")
        assert p.returncode == 0, p.out
        sid = ID_RE.search(p.out).group(0)
        xml = env.schedules_dir / f"{sid}.xml"
        cmd = env.schedules_dir / f"{sid}.cmd"
        assert xml.is_file() and cmd.is_file()
        text = xml.read_bytes().decode("utf-16")
        assert "StartWhenAvailable" in text
        assert "PT6H" in text and "PT18H" in text
        body = cmd.read_text()
        assert "STEPPER_HOME" in body and str(env.proj) in body
        assert f"schedule fire {sid}" in body
        log = (env.logs / "schtasks.log").read_text()
>       assert "/Create" in log and "/XML" in log and f"\\Stepper\\{sid}" in log
E       AssertionError: assert ('/Create' in '/Create /XML /tmp/pytest-of-root/pytest-404/test_windows_task_is_registere0/proj/schedules/5fab5ec2.xml /TN \\Stepper\x05fab5ec2 /F\n' and '/XML' in '/Create /XML /tmp/pytest-of-root/pytest-404/test_windows_task_is_registere0/proj/schedules/5fab5ec2.xml /TN \\Stepper\x05fab5ec2 /F\n' and '\\Stepper\\5fab5ec2' in '/Create /XML /tmp/pytest-of-root/pytest-404/test_windows_task_is_registere0/proj/schedules/5fab5ec2.xml /TN \\Stepper\x05fab5ec2 /F\n')

plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py:355: AssertionError
=========================== short test summary info ============================
FAILED plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py::test_add_daily_prints_id_next_run_and_job
FAILED plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py::test_cron_line_runs_fire_in_the_project_and_logs_to_the_schedule_log
FAILED plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py::test_list_prints_one_line_per_schedule
FAILED plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py::test_windows_task_is_registered_from_xml_and_a_cmd_wrapper
4 failed, 31 passed in 11.84s

## Ask: po

Four acceptance tests in `plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py` fail, and none can be fixed inside this ticket's Touches. I changed nothing in the code this round.

1. `test_add_daily_prints_id_next_run_and_job` and `test_list_prints_one_line_per_schedule` (lines 38 and 168): `DATE_TIME = r"\d{4}-\d{2}-\d{2} {t}"` is used with `.format(t=...)`. The `{4}` and `{2}` are read as format fields, so it raises `IndexError: Replacement index 4 out of range` before any output is checked. spec.md § Happy path (the printed line `next 2026-12-16 09:00`) says nothing that needs this. The test is broken. Option: double the braces in the regex.
2. `test_windows_task_is_registered_from_xml_and_a_cmd_wrapper` (line 355): the fake `schtasks` logs argv with `echo "$@"` under `/bin/sh` (dash), which expands `\5` in `\Stepper\5fab5ec2` as an octal escape when the random id starts with a digit. The test passes or fails by id (it passed in one of my two runs). spec.md says `id` matches `^[0-9a-f]{8}$`, so a leading digit is valid. The test is flaky by construction. Option: the fake logs with `printf '%s\n' "$@"`.
3. `test_cron_line_runs_fire_in_the_project_and_logs_to_the_schedule_log` (line 57) is right: spec.md § Happy path line 194 shows `cd '<project>' && STEPPER_HOME='<project>'`, always quoted. Ticket 04's `os_jobs._line` uses `shlex.quote`, which leaves a safe path bare. The fix is in `stepper/schedules/os_jobs.py` (not in Touches) and it flips two existing unit tests in `test_schedule_os_jobs.py` (`test_cron_daily_weekly_every`, `test_cron_checkout_sets_pythonpath`, which pin `cd ` unquoted). That is two files outside Touches, so I did not do it (I tried it and reverted). Option: a follow-up ticket for ticket 04's files that always single-quotes the cron line's paths, or widen this ticket's Touches to `stepper/schedules/os_jobs.py` and `stepper/tests/unit/test_schedule_os_jobs.py`.

## Consulted (po)

**Question:**

Four acceptance tests in `plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py` fail, and none can be fixed inside this ticket's Touches. I changed nothing in the code this round.

1. `test_add_daily_prints_id_next_run_and_job` and `test_list_prints_one_line_per_schedule` (lines 38 and 168): `DATE_TIME = r"\d{4}-\d{2}-\d{2} {t}"` is used with `.format(t=...)`. The `{4}` and `{2}` are read as format fields, so it raises `IndexError: Replacement index 4 out of range` before any output is checked. spec.md § Happy path (the printed line `next 2026-12-16 09:00`) says nothing that needs this. The test is broken. Option: double the braces in the regex.
2. `test_windows_task_is_registered_from_xml_and_a_cmd_wrapper` (line 355): the fake `schtasks` logs argv with `echo "$@"` under `/bin/sh` (dash), which expands `\5` in `\Stepper\5fab5ec2` as an octal escape when the random id starts with a digit. The test passes or fails by id (it passed in one of my two runs). spec.md says `id` matches `^[0-9a-f]{8}$`, so a leading digit is valid. The test is flaky by construction. Option: the fake logs with `printf '%s\n' "$@"`.
3. `test_cron_line_runs_fire_in_the_project_and_logs_to_the_schedule_log` (line 57) is right: spec.md § Happy path line 194 shows `cd '<project>' && STEPPER_HOME='<project>'`, always quoted. Ticket 04's `os_jobs._line` uses `shlex.quote`, which leaves a safe path bare. The fix is in `stepper/schedules/os_jobs.py` (not in Touches) and it flips two existing unit tests in `test_schedule_os_jobs.py` (`test_cron_daily_weekly_every`, `test_cron_checkout_sets_pythonpath`, which pin `cd ` unquoted). That is two files outside Touches, so I did not do it (I tried it and reverted). Option: a follow-up ticket for ticket 04's files that always single-quotes the cron line's paths, or widen this ticket's Touches to `stepper/schedules/os_jobs.py` and `stepper/tests/unit/test_schedule_os_jobs.py`.

**Answer:**

Three rulings, one per test.

1. `DATE_TIME` regex (lines 38, 168): RULING: TEST WRONG. spec.md line 197 says the CLI prints `next 2026-12-16 09:00`. The test's pattern has the right shape, but `.format()` reads `{4}`/`{2}` as format fields, so the test raises before it checks anything. The tester doubles the braces (`\d{{4}}-\d{{2}}-\d{{2}} {t}`). The code does not change.

2. schtasks fake log (line 355, conftest.py:45 `echo "$@"`): RULING: TEST WRONG. spec.md line 347 says "`id` matches `^[0-9a-f]{8}$`", so an id that starts with a digit is valid. dash's `echo` turns `\5...` into an octal escape, which makes the test pass or fail depending on the id. The tester changes the fake to `printf '%s\n' "$@" >> ...`. The code does not change.

3. Cron line quoting (line 57): RULING: CODE WRONG. spec.md § Happy path line 194 shows ``cd '<project>' && STEPPER_HOME='<project>' ... >> '<project>/schedules/3f9a2c1d.log'``. The paths are always single-quoted, and the test asks for exactly that. The fix goes in `stepper/schedules/os_jobs.py` `_line`, which must always single-quote cwd, env values and log path (escaping `'` as `'\''`). It also updates the two pinned tests in `stepper/tests/unit/test_schedule_os_jobs.py`. Do not widen ticket 05's Touches for this, because those are ticket 04's files. The orchestrator should open a fix ticket on ticket 04's files. Builder of 05: finish your own Touches. This test stays red until that fix ticket lands. Do not work around it in 05.

RULING: TEST WRONG (items 1 and 2), CODE WRONG (item 3, in ticket 04's files, not 05's)

## Review findings (round 2, acceptance tests)

the acceptance tests this ticket's `Acceptance:` line maps to it fail: `python3 -m pytest plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py -q`. the tester wrote them from spec.md, so make them pass; you cannot change them. if one asks for something spec.md does not say, add `## Ask: po` naming the test and the spec line, and stop. the last lines:

        cli(env, "schedule", "pause", b)
        p = cli(env, "schedule", "list")
        assert p.returncode == 0, p.out
        lines = {sid: [l for l in p.stdout.splitlines() if sid in l] for sid in (a, b)}
        assert len(lines[a]) == 1 and len(lines[b]) == 1, p.out
        assert "09:00" in lines[a][0] and "db_smoke" in lines[a][0]
>       assert re.search(DATE_TIME.format(t="09:00"), lines[a][0])
                         ^^^^^^^^^^^^^^^^^^^^^^^^^^^
E       IndexError: Replacement index 4 out of range for positional args tuple

plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py:168: IndexError
__________ test_windows_task_is_registered_from_xml_and_a_cmd_wrapper __________

env = namespace(tmp=PosixPath('/tmp/pytest-of-root/pytest-413/test_windows_task_is_registere0'), home=PosixPath('/tmp/pytest...dules.json'), schedules_dir=PosixPath('/tmp/pytest-of-root/pytest-413/test_windows_task_is_registere0/proj/schedules'))

    def test_windows_task_is_registered_from_xml_and_a_cmd_wrapper(env):
        p = cli(env, "schedule", "add", "--flow", "db_smoke", "--every", "6", "--at", "00:15",
                shim_system="Windows")
        assert p.returncode == 0, p.out
        sid = ID_RE.search(p.out).group(0)
        xml = env.schedules_dir / f"{sid}.xml"
        cmd = env.schedules_dir / f"{sid}.cmd"
        assert xml.is_file() and cmd.is_file()
        text = xml.read_bytes().decode("utf-16")
        assert "StartWhenAvailable" in text
        assert "PT6H" in text and "PT18H" in text
        body = cmd.read_text()
        assert "STEPPER_HOME" in body and str(env.proj) in body
        assert f"schedule fire {sid}" in body
        log = (env.logs / "schtasks.log").read_text()
>       assert "/Create" in log and "/XML" in log and f"\\Stepper\\{sid}" in log
E       AssertionError: assert ('/Create' in '/Create /XML /tmp/pytest-of-root/pytest-413/test_windows_task_is_registere0/proj/schedules/4a2dedd7.xml /TN \\Stepper\x04a2dedd7 /F\n' and '/XML' in '/Create /XML /tmp/pytest-of-root/pytest-413/test_windows_task_is_registere0/proj/schedules/4a2dedd7.xml /TN \\Stepper\x04a2dedd7 /F\n' and '\\Stepper\\4a2dedd7' in '/Create /XML /tmp/pytest-of-root/pytest-413/test_windows_task_is_registere0/proj/schedules/4a2dedd7.xml /TN \\Stepper\x04a2dedd7 /F\n')

plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py:355: AssertionError
=========================== short test summary info ============================
FAILED plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py::test_add_daily_prints_id_next_run_and_job
FAILED plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py::test_cron_line_runs_fire_in_the_project_and_logs_to_the_schedule_log
FAILED plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py::test_list_prints_one_line_per_schedule
FAILED plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py::test_windows_task_is_registered_from_xml_and_a_cmd_wrapper
4 failed, 31 passed in 12.45s

## Answer (repair round, cron quoting)

**Built**: `stepper/schedules/os_jobs.py`: a `CronBackend._sq` helper; `_line` now always single-quotes the cwd, `STEPPER_HOME`, `PYTHONPATH` and the log path (a `'` inside is written `'\''`). The python path stays `shlex.quote`d. `stepper/tests/unit/test_schedule_os_jobs.py`: the two pinned tests now expect the quoted form, plus `test_cron_quote_in_project_is_written_as_close_escape_reopen`. Test-first commit `test(stepper-ui-schedules): 05 failing test` (3 failed) came before the code.

**Proof**:
- `python3 -m pytest stepper/tests/unit/test_schedule_os_jobs.py stepper/tests/unit/test_schedule_api.py stepper/tests/unit/test_schedule_cli.py -q` -> `67 passed`.
- `python3 -m stepper schedule --help | grep -c run-now` -> `1`.
- Acceptance `-k test_cron_line_runs_fire_in_the_project` -> `1 passed`.
- `pyrepnix check` -> `0 new, 60 in baseline, 3 resolved`.
- Whole Test command: left to the conductor's gate.
- Story 1 acceptance: 32 passed, 3 failed; all three are the TEST WRONG rulings (two DATE_TIME braces, fake schtasks echo), left for the tester.

**Decisions**: only cwd, env values and log path are single-quoted always, as the ticket says; `%` escaping unchanged.

**Shortcuts taken**: none.

**Extra file**: none beyond Touches.

## Review findings (round 1, acceptance tests)

the acceptance tests this ticket's `Acceptance:` line maps to it fail: `python3 -m pytest plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py -q`. the tester wrote them from spec.md, so make them pass; you cannot change them. if one asks for something spec.md does not say, add `## Ask: po` naming the test and the spec line, and stop. the last lines:

        b = add_cli(env, "noop_smoke", "db_smoke", spec=("--weekly", "mon", "--at", "07:30"))
        cli(env, "schedule", "pause", b)
        p = cli(env, "schedule", "list")
        assert p.returncode == 0, p.out
        lines = {sid: [l for l in p.stdout.splitlines() if sid in l] for sid in (a, b)}
        assert len(lines[a]) == 1 and len(lines[b]) == 1, p.out
        assert "09:00" in lines[a][0] and "db_smoke" in lines[a][0]
>       assert re.search(DATE_TIME.format(t="09:00"), lines[a][0])
                         ^^^^^^^^^^^^^^^^^^^^^^^^^^^
E       IndexError: Replacement index 4 out of range for positional args tuple

plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py:168: IndexError
__________ test_windows_task_is_registered_from_xml_and_a_cmd_wrapper __________

env = namespace(tmp=PosixPath('/tmp/pytest-of-root/pytest-425/test_windows_task_is_registere0'), home=PosixPath('/tmp/pytest...dules.json'), schedules_dir=PosixPath('/tmp/pytest-of-root/pytest-425/test_windows_task_is_registere0/proj/schedules'))

    def test_windows_task_is_registered_from_xml_and_a_cmd_wrapper(env):
        p = cli(env, "schedule", "add", "--flow", "db_smoke", "--every", "6", "--at", "00:15",
                shim_system="Windows")
        assert p.returncode == 0, p.out
        sid = ID_RE.search(p.out).group(0)
        xml = env.schedules_dir / f"{sid}.xml"
        cmd = env.schedules_dir / f"{sid}.cmd"
        assert xml.is_file() and cmd.is_file()
        text = xml.read_bytes().decode("utf-16")
        assert "StartWhenAvailable" in text
        assert "PT6H" in text and "PT18H" in text
        body = cmd.read_text()
        assert "STEPPER_HOME" in body and str(env.proj) in body
        assert f"schedule fire {sid}" in body
        log = (env.logs / "schtasks.log").read_text()
>       assert "/Create" in log and "/XML" in log and f"\\Stepper\\{sid}" in log
E       AssertionError: assert ('/Create' in '/Create /XML /tmp/pytest-of-root/pytest-425/test_windows_task_is_registere0/proj/schedules/a2da900b.xml /TN \\Stepper\x072da900b /F\n' and '/XML' in '/Create /XML /tmp/pytest-of-root/pytest-425/test_windows_task_is_registere0/proj/schedules/a2da900b.xml /TN \\Stepper\x072da900b /F\n' and '\\Stepper\\a2da900b' in '/Create /XML /tmp/pytest-of-root/pytest-425/test_windows_task_is_registere0/proj/schedules/a2da900b.xml /TN \\Stepper\x072da900b /F\n')

plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py:355: AssertionError
=========================== short test summary info ============================
FAILED plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py::test_add_daily_prints_id_next_run_and_job
FAILED plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py::test_list_prints_one_line_per_schedule
FAILED plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py::test_windows_task_is_registered_from_xml_and_a_cmd_wrapper
3 failed, 32 passed in 11.41s

## Ask: po

Three acceptance tests in `plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py` still fail (`3 failed, 32 passed`). The code is done, including the cron quoting repair (commit 5b6e9d3, `test_cron_line_runs_fire_in_the_project...` passes). The three that remain are test defects, which the earlier `## Consulted (po)` already ruled TEST WRONG for the first two. They are not fixed because the tester has not changed them yet, and I may not change tests or code for them. I changed nothing this round.

1. `test_add_daily_prints_id_next_run_and_job` (line 38): `DATE_TIME = r"\d{4}-\d{2}-\d{2} {t}"` goes through `.format(t="09:00")`, so `{4}` and `{2}` are read as format fields and it raises `IndexError: Replacement index 4 out of range` before it checks any output. spec.md line 197 gives the next-run text as `next 2026-12-16 09:00  (cron)`, which the CLI prints. Fix is in the test: `\d{{4}}-\d{{2}}-\d{{2}} {t}`.
2. `test_list_prints_one_line_per_schedule` (line 168): the same `DATE_TIME.format(t="09:00")` `IndexError`, same cause, same fix.
3. `test_windows_task_is_registered_from_xml_and_a_cmd_wrapper` (line 355): the fake `schtasks` in `conftest.py` logs argv with `echo "$@"`. Under `/bin/sh` (dash) `echo` turns `\4` in `\Stepper\4...` into an octal escape (the failing log shows `\Stepper\x072da900b` for id `a2da900b`), so the test passes or fails by the random id. spec.md line 347 says `id` matches `^[0-9a-f]{8}$`, so an id with a digit after `\Stepper\` is valid and the code is right. Fix is in the fake: log with `printf '%s\n' "$@"`.

Ruling asked: TEST WRONG for all three, so the tester fixes the tests (the regex braces and the fake schtasks log line). The code does not change.

## Consulted (po)

**Question:**

Three acceptance tests in `plans/stepper-ui-schedules/acceptance/test_story_1_schedule_flows_from_the_cli.py` still fail (`3 failed, 32 passed`). The code is done, including the cron quoting repair (commit 5b6e9d3, `test_cron_line_runs_fire_in_the_project...` passes). The three that remain are test defects, which the earlier `## Consulted (po)` already ruled TEST WRONG for the first two. They are not fixed because the tester has not changed them yet, and I may not change tests or code for them. I changed nothing this round.

1. `test_add_daily_prints_id_next_run_and_job` (line 38): `DATE_TIME = r"\d{4}-\d{2}-\d{2} {t}"` goes through `.format(t="09:00")`, so `{4}` and `{2}` are read as format fields and it raises `IndexError: Replacement index 4 out of range` before it checks any output. spec.md line 197 gives the next-run text as `next 2026-12-16 09:00  (cron)`, which the CLI prints. Fix is in the test: `\d{{4}}-\d{{2}}-\d{{2}} {t}`.
2. `test_list_prints_one_line_per_schedule` (line 168): the same `DATE_TIME.format(t="09:00")` `IndexError`, same cause, same fix.
3. `test_windows_task_is_registered_from_xml_and_a_cmd_wrapper` (line 355): the fake `schtasks` in `conftest.py` logs argv with `echo "$@"`. Under `/bin/sh` (dash) `echo` turns `\4` in `\Stepper\4...` into an octal escape (the failing log shows `\Stepper\x072da900b` for id `a2da900b`), so the test passes or fails by the random id. spec.md line 347 says `id` matches `^[0-9a-f]{8}$`, so an id with a digit after `\Stepper\` is valid and the code is right. Fix is in the fake: log with `printf '%s\n' "$@"`.

Ruling asked: TEST WRONG for all three, so the tester fixes the tests (the regex braces and the fake schtasks log line). The code does not change.

**Answer:**

TEST WRONG for all three. The code does not change. The tester fixes the tests:
1 and 2. In `test_story_1_schedule_flows_from_the_cli.py:14`, double the quantifier braces so `.format` leaves them alone: `DATE_TIME = r"\d{{4}}-\d{{2}}-\d{{2}} {t}"`. Keep `{t}` single. This fixes both line 38 and line 168.
3. In `conftest.py:45` (`_LOGGER`), log argv with `printf '%s\n' "$@"` instead of `echo "$@"`. `_LOGGER` also backs the fake `launchctl`. The change is safe there too, because it only stops escape mangling. The Windows test's `\Stepper\{sid}` check then holds for every valid id.
Builder: change nothing. Wait for the tester's fix, then rerun the acceptance file.

The product owner ruled the test wrong: leave it failing and finish the rest. The tester changes it once this ticket is resolved.

## Answer (po ruling round)

**Review fixes**: the po ruled TEST WRONG on the three remaining story-1 failures (`test_add_daily_prints_id_next_run_and_job`, `test_list_prints_one_line_per_schedule`: unescaped `{4}`/`{2}` in `DATE_TIME` under `.format`; `test_windows_task_is_registered_from_xml_and_a_cmd_wrapper`: fake `schtasks` logging with `echo`). See the latest `## Consulted (po)` above and decisions.md. I changed no code and no tests; the three stay failing for the tester to fix. Last run: 32 passed, 3 failed in story 1.
