# Give `stepper init` the browser offer, and make its "Next" lines and help name hello_stepper

Type: task
Status: open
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
