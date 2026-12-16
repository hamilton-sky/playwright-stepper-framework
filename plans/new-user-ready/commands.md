# Commands: new-user-ready

The real commands for this project, read from its own config (`pyproject.toml`, `CLAUDE.md`,
`.github/workflows/ci.yml`) and the accepted plan `plans/stepper-ui-schedules/commands.md`.
Approved by a human when the plan is approved. Workers read this file and must not change it.

Notes on the choices (all run while planning, on 2026-12-16, after the Setup line):
- No build step exists; Build byte-compiles every module. Lint is the browser-free workflow
  check CI runs (`validate`); it exits 0 and marks web flows `?` on this host because the
  pinned Playwright wants chromium 1194 and `/opt/pw-browsers` holds 1243.
- Test deselects one case, as the earlier plans did: `test_doc_paths_exist.py` reads the
  untracked `.claude/skills/feature-flow/SKILL.md`, which names a file this repo does not
  have. While planning: `1 failed (that one), 3154 passed, 1 skipped`.
- Security uses pyrepnix 0.2.2 (the newest, as the user asked) with `--changed origin/main`:
  it checks only the files this feature changes, against the committed baseline. The full
  `pyrepnix check` reports 91 pre-existing "new" findings on the untouched base (spec.md §
  Decisions), which this feature does not touch; ticket 07 records that number unchanged.
  Checked while planning: touching cli.py, project.py, launch.py, ui/app.py, ui/security.py
  gives `0 findings (0 new, 0 in baseline)`.
- `pytest` writes `reports/allure-results/` (pyproject `addopts`); it is git-ignored.
- Setup installs the unit suite's pins, `pyrepnix` and `ruff` into a fresh lane.
- A web flow run on this host needs `BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium`.
- No test may download a browser: tests replace `stepper.bootstrap.browser.install_command`.

Mode: `feature`
Setup: `python3 -m pip install -q 'playwright==1.56.0' 'python-dotenv>=1.0.0' 'PyYAML==6.0.3' 'pytest==9.0.2' 'pytest-asyncio==1.3.0' 'allure-pytest==2.15.3' 'allure-python-commons==2.15.3' 'anthropic==0.86.0' 'openai==2.31.0' 'groq==1.1.2' 'google-generativeai==0.8.6' 'numpy==2.4.2' 'Pillow>=12.1.0' 'starlette==1.7.0' 'Jinja2==3.1.6' 'uvicorn==0.54.0' 'httpx2==2.13.1' 'bandit>=1.8' 'ruff' 'pyrepnix'`
Build: `python3 -m compileall -q stepper poms`
Test: `python3 -m pytest stepper/tests/unit/ -q --deselect "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]"`
Lint: `python3 stepper/main.py validate`
Security: `pyrepnix check --changed origin/main`
Smoke: `python3 -m compileall -q stepper poms && python3 -m pytest stepper/tests/unit/test_cli.py stepper/tests/unit/test_project_folder.py -q`
Quick: `python3 -m pytest -q {changed:stepper/tests/unit/test_*.py}`
Acceptance: `python3 -m pytest plans/new-user-ready/acceptance -q`
Shared: `stepper/cli.py, README.md, stepper/ui/app.py`
Sensitive: `stepper/ui/security.py, stepper/ui/browser_install.py, stepper/bootstrap/browser.py, .github/workflows/, .pyrepnix-baseline.json`
Rules: `CLAUDE.md, docs/ui.md, docs/statuses-and-exit-codes.md`
Story first-run: `strict`
