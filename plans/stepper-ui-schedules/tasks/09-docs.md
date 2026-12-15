# Document schedules and deletes

Type: task
Status: open
Blocked by: 05, 06, 07, 08
Test first: no
Level: 1
Story: pages
Builder: docs
Touches: docs/schedules.md, docs/ui.md, CLAUDE.md

Users and agents learn the feature from the docs; `docs/ui.md` still says schedules
"come next".

- `docs/schedules.md` (new): what a schedule is, the three kinds and their CLI flags,
  the allowed every-N values, where things live (schedules.json, `schedules/<id>.log`,
  `.last.json`, the OS job per system), what happens when the computer is asleep or off
  on each system (macOS runs once on wake, Windows may start late with
  StartWhenAvailable, Linux cron skips it), how to see and remove a job by hand
  (`crontab -l`, `launchctl print gui/<uid>/com.stepper.schedule.<id>`, `schtasks /Query
  /TN \Stepper\<id>`), and that Windows was tested with a fake schtasks only.
- `docs/ui.md`: replace "Not here yet" with the Schedules page and the delete buttons
  (what each deletes, the confirmation, what is refused and why).
- `CLAUDE.md`: `stepper/schedules/` in the directory tree with one line per module,
  the `schedule` and `delete` commands under Run Commands, the new `docs/schedules.md` in the
  Instruction Routing table.

Every path a doc names must exist (`test_doc_paths_exist.py` checks them).

## Not in this ticket

- Code changes of any kind: tickets 02 to 08.

## Done when

- `python3 -m pytest stepper/tests/unit/test_doc_paths_exist.py -q --deselect "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]"`
  passes.
- `grep -c "stepper schedule add" docs/schedules.md` (the new file) prints a number above 0, and
  `docs/ui.md` no longer contains "come next".

```check
$ python3 -m pytest stepper/tests/unit/test_doc_paths_exist.py -q --deselect "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]"
prints passed
$ grep -c "stepper schedule add" docs/schedules.md
exit 0
$ grep -c "come next" docs/ui.md
exit nonzero
```

## Reference

- spec.md (all of it); map.md § Decisions so far (the per-OS behaviour and sources)
- docs/ui.md, CLAUDE.md, docs/job-runners.md (tone and layout)

## Answer
