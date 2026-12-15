# Run the bar end to end and record the results

Type: task
Status: open
Blocked by: 02, 03, 06, 08, 09, 10, 11
Test first: no
Level: 1

Run the bar from map.md and write what each command printed under `## Answer`. Resolve this
ticket even when a command fails: the conductor runs the acceptance tests itself once every
ticket is resolved, and a failure recorded here is what the final review reads.

1. The unit suite, with commands.md's one deselect (the untracked feature-flow SKILL.md):
   `python3 -m pytest stepper/tests/unit/ -q --deselect "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]"`.
   Record the pass count and that `test_ui_security.py`, `test_ui_pages.py`,
   `test_ui_live.py`, `test_ui_runs.py`, `test_ui_server.py`, `test_ui_launcher.py`,
   `test_run_progress.py` and `test_start_run.py` ran.
2. The three bar tests by name: (a) pages 200 with the token, refused without it and with a
   foreign Host (`test_ui_pages.py`, `test_ui_security.py`); (b) `db_smoke` + `noop_smoke`
   through the queue and the stream (`test_ui_live.py`); (c) the launcher files
   (`test_ui_launcher.py`).
3. `pyrepnix check`: exit 0, `0 new` (every severity counts, so the two agree).
4. The plain `pytest stepper/tests/unit/`, to record honestly that on this host it fails
   only the deselected SKILL.md case, which fails before the feature too.

Run only these commands: each finishes on its own, and none starts a server that outlives
it (the bar's tests start and stop their own).

## Not in this ticket

- Fixing a failure: record it; the conductor and the final review decide what reopens.

## Done when

- The unit suite and `pyrepnix check` have been run and their output is recorded in the
  Answer, with each of the three bar tests named.

```check
$ python3 -m pytest stepper/tests/unit/test_ui_security.py stepper/tests/unit/test_ui_pages.py stepper/tests/unit/test_ui_live.py stepper/tests/unit/test_ui_launcher.py -q
prints passed
$ pyrepnix --no-color check
prints 0 new
```

## Reference

- map.md § Destination (the bar)
- commands.md (Test, Security)

## Answer
