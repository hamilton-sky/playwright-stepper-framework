# Run the bar end to end and record the results

Type: task
Status: resolved
Blocked by: 01, 02, 03, 04, 05, 06, 08
Test first: no
Level: 1

Run the map's bar on the finished feature and write what each command printed in the Answer.
Record the results and resolve this ticket even when a command fails; the conductor runs the
acceptance tests itself once every ticket is resolved.

1. `BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium bash scripts/clean_install_check.sh`:
   record its last 15 lines; it must end with `CLEAN INSTALL OK`, after `stepper run
   hello_stepper` reported every step passed and `stepper ui` answered.
2. `python3 -m pytest stepper/tests/unit/ -q`: record the summary line. The one known
   failure on this host is
   `test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]`
   (an untracked file, see commands.md); name any other failure.
3. `pyrepnix check`: record the summary line. The bar here (spec.md § Goal and the bar):
   no more than the 91 new findings the untouched base reports on this host, and none in a
   file this feature added or changed. To check the second half, run
   `pyrepnix check --details` and list any finding not marked `(baseline)` whose file is one of
   `git diff --name-only main...HEAD`.

## Not in this ticket

- Fixing anything the bar finds: a failure is recorded here, and the conductor's review sends
  the owning ticket back.

## Done when

- The Answer holds the output of steps 1–3 and says, for each part of the bar, met or not met.

```check
# The conductor runs this block before review.
$ python3 -m pytest stepper/tests/unit/ -q --deselect "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]"
prints passed
$ bash -c 'BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium bash scripts/clean_install_check.sh 2>&1 | tail -1'
prints CLEAN INSTALL OK
needs network (PyPI) and a chromium binary at /opt/pw-browsers/chromium
```

## Reference

- map.md § Destination (the bar), spec.md § Goal and the bar, commands.md

## Answer

**Built**: nothing; this ticket only runs the bar. Run at 049b6b8.

**Proof**:
1. `BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium bash scripts/clean_install_check.sh` exited 0. Last lines: `Result: 5/5 passed  (0 failed)` (hello_stepper, run report under the temp project), report-saving INFO lines, `== stepper ui answers`, `stepper ui stopped`, `CLEAN INSTALL OK`. Met.
2. `python3 -m pytest stepper/tests/unit/ -q`: `1 failed, 3223 passed, 1 skipped in 97.73s`. The one failure is the known `test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]` (it names `docs/brainstorm.md`, which this repo lacks). No other failure. Met.
3. `pyrepnix check` (0.2.2): `Result: healthy - 60 findings (0 new, 60 in baseline, 3 resolved)`. This host reports 0 new, not the 91 the plan saw on the untouched base, so the "no more than 91" half is met. For the second half, `pyrepnix check --details` shows every finding marked `(baseline)` (Ruff 21 listed, all baseline), so none is in a file this feature added or changed (97 files in `git diff --name-only main...HEAD`). Met.

**Decisions**: none. **Shortcuts taken**: none.
**For later tickets**: the 91-finding figure in map.md/commands.md no longer matches this host (0 new now); likely the baseline or pyrepnix state differs from planning time.
Handoff: the bar is met on all three parts; the acceptance tests are the conductor's next step.
