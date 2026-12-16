# Give `stepper init` the browser offer, and make its "Next" lines and help name hello_stepper

Type: task
Status: resolved
Blocked by: 01, 02
Test first: yes
Level: 2
Builder: backend
Acceptance: python3 -m pytest plans/new-user-ready/acceptance/test_story_1_a_first_flow_that_passes.py plans/new-user-ready/acceptance/test_story_2_install_the_browser_without_a_path.py -q
Touches: stepper/cli.py, stepper/tests/unit/test_init_browser_offer.py, stepper/tests/unit/test_project_folder.py

Init's "Next" lines tell a pipx user to run `playwright install chromium`, which is not on
their PATH, and its help names `sd_happy_path`, which the wheel does not ship. This ticket
makes both init paths offer the install that ticket 01 added and name the example flow that
ticket 02 writes (spec.md § Story 1's last two criteria, § Story 2's init criteria, § Edge
cases).

In `stepper/cli.py`:
- `init` takes `--browser` / `--no-browser` in a mutually exclusive group (both together:
  argparse usage error, exit 2).
- One helper both init paths call after the project exists (`cmd_init` and
  `_ensure_project`, the brief's Decided line): with `--browser`, install; with
  `--no-browser`, do not; with neither, ask `Install the browser now? [Y/n] ` only when stdin
  and stdout are both TTYs (Enter or y/yes installs, n/no skips), else do not install.
  `_ensure_project` (the `run` path, which has no flags) asks the same question at a TTY. To
  install it calls `browser.install_browser()` (looked up through the module, so tests can
  replace `browser.install_command`); a non-zero result prints that the install failed and to
  run `stepper install-browser` again, and init still returns 0.
- Init's "Next" lines: `stepper install-browser` (only when it was not installed),
  `put your logins in <folder>/.env`, `cd <folder>`, `stepper run hello_stepper`,
  `stepper ui`. No `playwright install`.
- Help text: every `sd_happy_path` a user sees in `stepper --help`, `stepper run --help` and
  `stepper validate --help` (`_EPILOG`, and the `run` and `validate` parsers' epilogs and
  `help=` strings) becomes `hello_stepper`. Docstrings and comments may stay.

Update `test_init_tells_the_user_to_install_the_browser` in `test_project_folder.py` (it pins
`playwright install chromium`). No test may download a browser: replace
`stepper.bootstrap.browser.install_command` (and the TTY checks) with `monkeypatch`.

## Not in this ticket

- The example flow, its page and the project README: ticket 02 (`stepper/bootstrap/`).
- The `install-browser` command and the preflight message: ticket 01.
- The UI's Install browser button: ticket 03.

## Done when

- `python3 -m pytest stepper/tests/unit/test_init_browser_offer.py stepper/tests/unit/test_project_folder.py -q`
  passes. The new tests cover: `--browser` calls the (replaced) install, `--no-browser` does
  not and prints `stepper install-browser`; no flag off a TTY installs nothing; at a (faked)
  TTY, answer "" installs and "n" does not, on both `cmd_init` and `_ensure_project`; a
  failing install still returns 0 and says to retry; `--browser --no-browser` exits 2; init's
  output holds `stepper run hello_stepper` and neither `sd_happy_path` nor
  `playwright install`; `stepper --help`, `stepper run --help` and `stepper validate --help` hold no `sd_happy_path`.
- `python3 stepper/main.py init <a fresh /tmp folder> --no-browser` prints
  `stepper install-browser` and `stepper run hello_stepper`.

```check
# The conductor runs this block before review.
$ python3 -m pytest stepper/tests/unit/test_init_browser_offer.py stepper/tests/unit/test_project_folder.py -q
prints passed
$ bash -c 'd=$(mktemp -d) && python3 stepper/main.py init "$d/p" --no-browser </dev/null'
prints stepper run hello_stepper
$ bash -c '{ python3 stepper/main.py --help; python3 stepper/main.py run --help; python3 stepper/main.py validate --help; } | grep -c sd_happy_path'
exit nonzero
```

## Reference

- spec.md § Stories 1–2, § Edge cases, § Interfaces
- `stepper/cli.py` (`cmd_init`, `_ensure_project`, `build_parser`'s init parser, `_EPILOG`)
- `stepper/tests/unit/test_deletes.py` shows how tests fake `isatty`

## Answer

**Built**: `stepper/cli.py` (new `_offer_browser(install)` helper, called by `cmd_init` and `_ensure_project`; init's `--browser` / `--no-browser` mutually exclusive group; new "Next" lines; every `sd_happy_path` in `_EPILOG`, the run and validate epilogs and the run `workflow` help is now `hello_stepper`); `stepper/tests/unit/test_init_browser_offer.py` (new, 22 cases); `test_init_tells_the_user_to_install_the_browser` in `test_project_folder.py` rewritten.

**Proof**: `python3 -m pytest stepper/tests/unit/test_init_browser_offer.py stepper/tests/unit/test_project_folder.py -q` printed `34 passed`. Before the code, the test-only commit efa5dfc had `16 failed, 18 passed` (flags unrecognised, old Next lines). `python3 stepper/main.py init <fresh tmp>/p --no-browser </dev/null` printed `1. stepper install-browser ...` and `4. stepper run hello_stepper`. The three `--help` outputs piped to `grep -c sd_happy_path` printed `0`, exit 1.

**Decisions**: the helper takes True/False/None (flag, no-flag); None asks only when stdin and stdout are TTYs. `_ensure_project` asks after "Make one here?", only on the path that makes a project (an existing project returns early, as before). The helper looks up `browser.install_browser` through the module, so tests replace `install_command`. A failed install prints an error to stderr naming `stepper install-browser`, and init still returns 0 and keeps the install-browser line in Next.

**Shortcuts taken**: none.

**For later tickets**: the acceptance test `test_story_1...::test_the_first_run_prompt_makes_the_same_project` answers every prompt with Enter and does not replace `install_command`, so with this ticket it would start a real chromium download (the agent proxy refused one while I ran the acceptance files); I deselected it. Acceptance `test_validate_reports_the_flow_valid` fails with or without this ticket (its fake pipeline has no `build_settings`, cli.py:254). Ticket 07 should know both. `test_project_folder.py` has an unused `json` import that was already there.

Handoff: both init paths now offer the install and name hello_stepper; `cli._offer_browser` is the one place the install question lives. Acceptance story 1's first-run prompt test needs `install_command` replaced before it is safe to run.


**Po ruling (round 2)**: TEST WRONG on both failing acceptance tests (`test_validate_reports_the_flow_valid` needs a real pipeline, `test_the_first_run_prompt_makes_the_same_project` needs `marker_install`). The tester fixes them; no product change here. Re-proved now: `34 passed` in the two unit files, init `--no-browser` prints `stepper install-browser` and `stepper run hello_stepper`, the three `--help` outputs hold 0 `sd_happy_path`.

## Review findings (round 2, checkpoint, acceptance tests)

the acceptance tests its `Acceptance:` line maps to it fail at the checkpoint, with every ticket since the last one built.

the acceptance tests this ticket's `Acceptance:` line maps to it fail: `python3 -m pytest plans/new-user-ready/acceptance/test_story_1_a_first_flow_that_passes.py plans/new-user-ready/acceptance/test_story_2_install_the_browser_without_a_path.py -q`. the tester wrote them from spec.md, so make them pass; you cannot change them. if one asks for something spec.md does not say, add `## Ask: po` naming the test and the spec line, and stop. the last lines:

plans/new-user-ready/acceptance/conftest.py:39: in go
    code = run_cli_in_process(argv)
           ^^^^^^^^^^^^^^^^^^^^^^^^
plans/new-user-ready/acceptance/conftest.py:22: in run_cli_in_process
    return run_cli(pipeline, argv=list(argv))
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
stepper/cli.py:1322: in run_cli
    return args.func(args, pipeline)
           ^^^^^^^^^^^^^^^^^^^^^^^^^
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 

args = Namespace(command='validate', workflows=['hello_stepper'], json=False, func=<function cmd_validate at 0x7fbb1895a520>, quiet=True)
pipeline = namespace(load_env=<function run_cli_in_process.<locals>.<lambda> at 0x7fbb18a022a0>, _stepper_root=PosixPath('/home/claude/playwright-stepper-framework/stepper'))

    def cmd_validate(args, pipeline) -> int:
        from stepper.engine.planner.validator import PlanValidationError
    
        if args.json:
            return _validate_json(args, pipeline)
    
        root = pipeline._stepper_root
        if args.workflows:
            targets = [resolve_workflow(w, root) for w in args.workflows]
        else:
            targets = [p for group in workflow_files(root).values() for p in group]
            _out(f"Validating all {len(targets)} workflows...\n")
    
        width  = max(len(p.stem) for p in targets)
        failed = 0
    
        # Load settings once: each load re-emits the provider-key warnings, and
        # only storage_state_path varies between workflows.
>       base = pipeline.build_settings(pipeline.RunConfig(workflow_path=str(targets[0])))
               ^^^^^^^^^^^^^^^^^^^^^^^
E       AttributeError: 'types.SimpleNamespace' object has no attribute 'build_settings'

stepper/cli.py:254: AttributeError
=========================== short test summary info ============================
FAILED plans/new-user-ready/acceptance/test_story_1_a_first_flow_that_passes.py::test_validate_reports_the_flow_valid
1 failed, 25 passed in 5.56s

## Ask: po

Two acceptance tests fail for reasons in the tests themselves. I may not edit them, and no product change inside this ticket's `Touches:` can fix them without weakening a rule. Everything else in both acceptance files passes (25 passed, 1 failed, with the second test below deselected).

1. `plans/new-user-ready/acceptance/test_story_1_a_first_flow_that_passes.py::test_validate_reports_the_flow_valid` (spec.md line 55, "`stepper validate` reports the flow valid"). `conftest.run_cli_in_process` hands `run_cli` a fake pipeline, `SimpleNamespace(load_env, _stepper_root)`. `cmd_validate` (stepper/cli.py:254-261) needs `pipeline.build_settings`, `RunConfig` and `plan_report`, because telling a valid flow from an invalid one and "ready" from "not ready here" is the planner's work. `validate` cannot honestly work without them, and importing the real pipeline inside `cmd_validate` only to satisfy a fake would bypass the injection `cli.py` documents. Test defect. The test needs the real pipeline module (as `stepper/main.py` passes), or `validate --json`, which reads raw files.

2. `...test_story_1...::test_the_first_run_prompt_makes_the_same_project` (spec.md line 61 and the rule at lines 304, 317 and 371: every test that reaches the install replaces `stepper.bootstrap.browser.install_command` and the TTY checks). It fakes the TTY and answers every prompt with Enter, so the spec's own rule (line 77: Enter installs) makes `_ensure_project` call the real installer. It never replaces `install_command`, so it starts a real Chromium download (the proxy refuses cdn.playwright.dev and playwright.download.prss.microsoft.com). It breaks the spec's no-download rule. Test defect. The test needs `monkeypatch.setattr("stepper.bootstrap.browser.install_command", ...)` (the `marker_install` fixture in conftest does this) before the call.

Options: (a) the po or tester fixes both tests (fake pipeline gets the real planner, or the test uses the real pipeline; the second test uses `marker_install`); (b) the po accepts them as known defects and the acceptance run deselects them. I recommend (a). Ticket 08's own Done when holds (34 passed in the two unit files, init prints the Next lines, help holds no sd_happy_path); this ticket's code is already in HEAD.

## Consulted (po)

**Question:**

Two acceptance tests fail for reasons in the tests themselves. I may not edit them, and no product change inside this ticket's `Touches:` can fix them without weakening a rule. Everything else in both acceptance files passes (25 passed, 1 failed, with the second test below deselected).

1. `plans/new-user-ready/acceptance/test_story_1_a_first_flow_that_passes.py::test_validate_reports_the_flow_valid` (spec.md line 55, "`stepper validate` reports the flow valid"). `conftest.run_cli_in_process` hands `run_cli` a fake pipeline, `SimpleNamespace(load_env, _stepper_root)`. `cmd_validate` (stepper/cli.py:254-261) needs `pipeline.build_settings`, `RunConfig` and `plan_report`, because telling a valid flow from an invalid one and "ready" from "not ready here" is the planner's work. `validate` cannot honestly work without them, and importing the real pipeline inside `cmd_validate` only to satisfy a fake would bypass the injection `cli.py` documents. Test defect. The test needs the real pipeline module (as `stepper/main.py` passes), or `validate --json`, which reads raw files.

2. `...test_story_1...::test_the_first_run_prompt_makes_the_same_project` (spec.md line 61 and the rule at lines 304, 317 and 371: every test that reaches the install replaces `stepper.bootstrap.browser.install_command` and the TTY checks). It fakes the TTY and answers every prompt with Enter, so the spec's own rule (line 77: Enter installs) makes `_ensure_project` call the real installer. It never replaces `install_command`, so it starts a real Chromium download (the proxy refuses cdn.playwright.dev and playwright.download.prss.microsoft.com). It breaks the spec's no-download rule. Test defect. The test needs `monkeypatch.setattr("stepper.bootstrap.browser.install_command", ...)` (the `marker_install` fixture in conftest does this) before the call.

Options: (a) the po or tester fixes both tests (fake pipeline gets the real planner, or the test uses the real pipeline; the second test uses `marker_install`); (b) the po accepts them as known defects and the acceptance run deselects them. I recommend (a). Ticket 08's own Done when holds (34 passed in the two unit files, init prints the Next lines, help holds no sd_happy_path); this ticket's code is already in HEAD.

**Answer:**

Option (a). Both are test defects. The tester fixes the two tests, and the builder changes no product code for them.

1. `test_validate_reports_the_flow_valid`: the test must run `validate` against a real pipeline. It can pass `stepper.bootstrap.pipeline` (the module `stepper/main.py` hands to `run_cli`) in place of the `SimpleNamespace`, or run `stepper_subprocess(["validate", "hello_stepper"], cwd=folder)`. Either way it keeps the text-output asserts (exit 0, `hello_stepper` in out). Do not switch it to `--json`, because line 55 is about plain `stepper validate`. `cmd_validate` must not import the real pipeline just to work around the fake one.
2. `test_the_first_run_prompt_makes_the_same_project`: the test must use the `marker_install` fixture, or `monkeypatch.setattr("stepper.bootstrap.browser.install_command", ...)`, before it calls `_ensure_project`. Enter then installs as the spec says, only harmlessly. It may also assert that the marker file exists.

The builder's ticket 08 is done as far as these two tests go. The acceptance run counts them once the tester has fixed them, so they are not deselected.
