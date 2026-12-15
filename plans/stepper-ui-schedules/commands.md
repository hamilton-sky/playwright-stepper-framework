# Commands: stepper-ui-schedules

The real commands for this project, read from its own config (`pyproject.toml`,
`CLAUDE.md`, `.github/workflows/`) and the accepted plan `plans/stepper-ui/commands.md`,
whose commands were run while planning this one. Approved by a human when the plan is
approved. Workers read this file and must not change it.

Notes on the choices:
- No build step exists; Build byte-compiles every module. Lint is the browser-free
  workflow check CI runs. Security is the pyrepnix gate (ruff + bandit, new findings
  fail; baseline in `.pyrepnix-baseline.json`). While planning it printed
  `0 new, 60 in baseline`. A new bandit finding this feature needs (a `subprocess` call
  to `crontab`, `launchctl` or `schtasks`) carries `# nosec <id> - <reason>` on its line,
  as `stepper/ui/launcher.py` and `stepper/agent_api.py` do.
- Test deselects one case, as stepper-ui's did: `test_doc_paths_exist.py` reads the
  untracked `.claude/skills/feature-flow/SKILL.md`, which names a file this repo does not
  have. While planning: `2757 passed, 1 skipped, 1 deselected`.
- `pytest` writes `reports/allure-results/` (pyproject `addopts`); it is git-ignored.
- Setup installs the unit suite's pins into a fresh lane, unchanged from stepper-ui.
- No test may reach the real `crontab`, `launchctl` or `schtasks`: tests put fakes first
  on `PATH` and point `HOME` (and `STEPPER_HOME`) at temp folders.

Mode: `feature`
Setup: `python3 -m pip install -q 'playwright==1.56.0' 'python-dotenv>=1.0.0' 'PyYAML==6.0.3' 'pytest==9.0.2' 'pytest-asyncio==1.3.0' 'allure-pytest==2.15.3' 'allure-python-commons==2.15.3' 'anthropic==0.86.0' 'openai==2.31.0' 'groq==1.1.2' 'google-generativeai==0.8.6' 'numpy==2.4.2' 'Pillow>=12.1.0' 'starlette==1.7.0' 'Jinja2==3.1.6' 'uvicorn==0.54.0' 'httpx2==2.13.1' 'bandit>=1.8'`
Build: `python3 -m compileall -q stepper poms`
Test: `python3 -m pytest stepper/tests/unit/ -q --deselect "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]"`
Lint: `python3 stepper/main.py validate`
Security: `pyrepnix check`
Smoke: `python3 -m compileall -q stepper poms && python3 -m pytest stepper/tests/unit/test_cli.py stepper/tests/unit/test_run_tools.py -q`
Quick: `python3 -m pytest -q {changed:stepper/tests/unit/test_*.py}`
Acceptance: `python3 -m pytest plans/stepper-ui-schedules/acceptance -q`
Shared: `pyproject.toml, stepper/cli.py, stepper/agent_api.py, stepper/ui/app.py, stepper/ui/static/app.css`
Sensitive: `stepper/ui/security.py, stepper/schedules/store.py, stepper/engine/reporter/run_report_reporter.py, stepper/engine/reporter/run_lock.py, stepper/schedules/os_jobs.py, .pyrepnix-baseline.json`
Rules: `CLAUDE.md, docs/statuses-and-exit-codes.md, docs/ui.md`
Story schedules: `strict`
Story pages: `strict`
