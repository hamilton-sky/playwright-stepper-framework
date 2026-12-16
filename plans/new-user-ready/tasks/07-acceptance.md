# Run the bar end to end and record the results

Type: task
Status: open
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
