# Keep the checked repo and the results apart

## The choice that matters most

A project keeps its flows, rules and logins where they are, usually inside the repo it checks. Only the **results** move: `[results] location` in `stepper.toml` names a folder or a git repo. Runs never touch the network. With a git URL they are saved in a local folder first, and `stepper publish` sends the ones you name, because screenshots can show private data.

shammai asked for this on 2026-12-26 and said to build parts 1 and 2 of the proposal.

## Goal

You can check one repo and keep every report and screenshot in another place, a path or a git URL, and each report says which repo and commit was checked.

## Done when

1. With `[results] location = "../results"` a run started in the project writes its report under `../results/reports/`, and nothing in the project. Flows and sites of the project are still found by name. Test: `pytest stepper/tests/unit/test_separate_results.py`
2. `runs`, `compare`, `delete`, the UI, MCP and `heal apply` read the same folder. Same file.
3. A relative path is read from the folder of `stepper.toml`, whichever folder the command starts in. `STEPPER_RESULTS` and `STEPPER_CHECK_REPO` win over the file and must not be relative. Same file.
4. A project without these settings works as before. Same file.
5. Wrong input is refused with the fix, before a run starts: a folder that does not exist, an unknown key, a file that is not valid TOML, a URL with a password or token in it, a URL type git cannot push to. Same file.
6. `metadata.json` holds the checked repo's name, address, commit, branch and whether it had uncommitted changes. `read_run`, `stepper runs ID` and the UI's Run page show it. No local path and no login is in it. A folder that is not a git repo gives the name only. Same file.
7. `stepper publish ID...` copies the runs to `reports/` in the results repo, commits and pushes. It works on an empty repo, on one whose `.gitignore` lists `reports/`, and when someone else pushed first. One id of a `--viewports` run brings its other sizes. Test: `pytest stepper/tests/unit/test_publish.py`
8. `publish` asks first at a terminal and needs `--yes` elsewhere. It refuses a run that is still going, an unknown id, and a location that is not a git URL. A run that is already there makes no commit. Same file.
9. `pytest stepper/tests/unit/` has no failures and no new skips.

## Files

- `stepper/bootstrap/project.py`: reads the two settings, `reports_dir`, the starter `stepper.toml`
- `stepper/bootstrap/checked_repo.py`: new, the repo, commit and branch of a folder
- `stepper/bootstrap/pipeline.py`: records the checked repo; `heal apply` reads the same reports folder
- `stepper/bootstrap/reporting.py`: refuses a results folder that does not exist
- `stepper/engine/reporter/run_report_reporter.py`: saves `checked_repo` in `metadata.json`
- `stepper/agent_api.py`: `read_run` gives `checked_repo`; `request_id` guards the results setting too
- `stepper/publish.py`: new, sends runs to the results repo
- `stepper/cli.py`: the `publish` command, the checked repo in `runs ID`, the settings check
- `stepper/ui/app.py`, `stepper/ui/templates/run.html`: the checked repo on the Run page
- `stepper/tests/unit/test_separate_results.py`: new, lines 1 to 6
- `stepper/tests/unit/test_publish.py`: new, lines 7 and 8, against a local bare git repo
- `docs/separate-results.md`: new, how to use it
- `AGENTS.md`: the command, the modules and the doc
- `README.md`, `CHANGELOG.md`: the same in short
- `docs/statuses-and-exit-codes.md`: the exit codes of `publish`

## What is stored

`metadata.json` gets `checked_repo`. An older Stepper ignores it, and ignores the two new tables in `stepper.toml`, so it saves in the project's own `reports/`.

## Not included

- Downloading and starting the checked repo from its URL (part 3). `[check] repo` may be a URL now, but it is only written down.
- A Publish button in the UI, and publishing by itself after a run.
- Reading runs back from the results repo.
- Moving old reports. They stay in the project's `reports/` until you move them.
- Saved logins, baselines and the heal cache. They stay in the project's `artifacts/`: they belong to the checks, and logins must not be published.
- stepper-mailbox, which looks in the project's own `reports/`.

## The way you chose

**Chosen:** a setting in `stepper.toml`, read by `reports_dir`, which every reader and writer already uses.
**Rejected:** `STEPPER_HOME` pointed at the results repo. It works today, but it moves the whole project, so flows and rules in the checked repo are no longer found.
**Rejected:** running inside a clone of the results repo. Every run would need the network, and the clone downloads everyone's pictures.
