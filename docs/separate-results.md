# Keep the results out of the repo you check

By default a run's report and screenshots go to `reports/` in the Stepper project folder. When
that folder is inside the repo you check, the two settings here keep them apart. They go in the
project's `stepper.toml`:

```toml
[check]
repo = ".."                                        # the repo you check

[results]
location = "https://github.com/me/my-results.git"  # where its reports go
```

Each takes a folder or a git URL. A folder that is not a full path is read from the folder of
`stepper.toml`. Only the results move. Your flows, sites, `style_rules.json`, `.env` and
`artifacts/` (saved logins, baselines, the heal cache) stay in the project.

## Results in a folder

```toml
[results]
location = "../../my-results"
```

Runs are saved in `my-results/reports/<run_id>/`. `stepper runs`, `compare`, `delete`, the UI and
MCP all read that folder. It must exist: a run refuses a folder that is not there, so a typing
mistake does not become a new folder.

If the folder is a git repo, commit and push it yourself. A folder made by `stepper init` has
`reports/` in its `.gitignore`; remove that line first.

## Results in a git repo

With a git URL, runs are saved on your computer first, in `~/.stepper/results/<name>-<code>/`.
A run never uses the network for this. You choose what to send:

```bash
stepper runs                                            # the run ids
stepper publish 2026-12-26_22-25-27_shop_check_001      # asks first; --yes skips the question
```

- It adds the runs under `reports/`, commits, and pushes to the repo's default branch.
- It uses the git login your computer already has. Never put a login in the URL: Stepper refuses it.
- One id of a `--viewports` run brings its other sizes.
- A run that is already there is not sent again, and a different run with the same id is refused.
- Files that only matter on your computer are left out: `run.lock`, `launch.json`, `report.zip`.

**Use a private repo.** Screenshots and logs show what was on the page, and logs name folders on
your computer. Git keeps what was pushed, also after you delete it.

`runs` and `compare` read the runs on your computer. They do not download other people's runs.

## Which version was checked

With `[check] repo` set to a folder, each report records that repo's name, address, branch and
commit, and whether it had uncommitted changes. `stepper runs <run_id>` and the run's page in the
UI show it:

```
checked: my-app a1b2c3d (main), with uncommitted changes
```

It is the commit in that folder when the run started. Stepper opens your app at its address and
cannot tell which version is running there, so start the app from the same folder.

With a URL, only the name and address are recorded. Stepper does not download the repo or start
the app.

## Good to know

- `STEPPER_RESULTS` and `STEPPER_CHECK_REPO` win over the file, in the shell or in `.env`. They
  take a full path or a git URL.
- The two tables need Python 3.11 or newer. On 3.10 use the variables.
- Reports from before you changed the setting stay in the old folder. Move them to
  `<new folder>/reports/` to see them again.
- stepper-mailbox looks for reports in the project's own `reports/`. Leave `[results]` out of a
  project it runs.
