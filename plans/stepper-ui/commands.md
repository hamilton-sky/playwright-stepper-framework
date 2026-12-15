# Commands: stepper-ui

The real commands for this project, read from its own config (`.github/workflows/ci.yml`,
`pyproject.toml`, `CLAUDE.md`) and the earlier plan `plans/brightsky-verify/commands.md`.
Approved by a human when the plan is approved. Workers read this file and must not change it.

Notes on the choices:
- This project has no build step and no linter configured before ticket 01. Build
  byte-compiles every module (catches syntax errors), as in brightsky-verify. Lint is the
  browser-free workflow check CI's "Validate all workflows" step runs.
- Security is the gate check the brief adds: `pyrepnix check` (ruff + bandit, failing on
  findings not in `.pyrepnix-baseline.json`). Its `severity-threshold` is `info`, so every
  new finding fails it, bandit LOW included: the exit code and the printed `N new` always
  agree, and "no new findings" in the bar means `0 new`. A new LOW finding that is
  intended (a `subprocess` call this feature needs) carries `# nosec <id> - <reason>` on
  its line (spec.md § Decisions, "Every severity counts"). It cannot pass before ticket 01
  configures it, so every other ticket is ordered after 01.
- Setup: on this host neither the unit suite's dependencies (pytest-asyncio, playwright,
  the AI clients) nor bandit are installed, so Test cannot even collect. Setup installs
  requirements.txt's pins except `sentence-transformers` (pulls in torch; the unit suite
  does not need it: 2605 passed without it on a scratch copy), plus bandit and the UI's
  pins. It installs dependencies only, never `pip install -e .`: the unit conftest puts the
  checkout's own root first on `sys.path`, so a lane tests its own code.
- Test deselects one case: `test_doc_paths_exist.py` reads every `.md` under `.claude/`,
  including the untracked, git-excluded `.claude/skills/feature-flow/SKILL.md` the
  feature-flow install added, which names a `docs/brainstorm.md` this repo does not have.
  It fails before this feature starts and does not exist in CI. Every other case runs.
- Quick runs the unit test files a ticket changed.
- There is no `Run:` line: `stepper ui` is what the plan builds.

Mode: `feature`
Setup: `python3 -m pip install -q 'playwright==1.56.0' 'python-dotenv>=1.0.0' 'PyYAML==6.0.3' 'pytest==9.0.2' 'pytest-asyncio==1.3.0' 'allure-pytest==2.15.3' 'allure-python-commons==2.15.3' 'anthropic==0.86.0' 'openai==2.31.0' 'groq==1.1.2' 'google-generativeai==0.8.6' 'numpy==2.4.2' 'Pillow>=12.1.0' 'starlette==1.7.0' 'Jinja2==3.1.6' 'uvicorn==0.54.0' 'httpx2==2.13.1' 'bandit>=1.8'`
Build: `python3 -m compileall -q stepper poms`
Test: `python3 -m pytest stepper/tests/unit/ -q --deselect "stepper/tests/unit/test_doc_paths_exist.py::test_every_named_path_exists[.claude/skills/feature-flow/SKILL.md]"`
Lint: `python3 stepper/main.py validate`
Security: `pyrepnix check`
Smoke: `python3 -m compileall -q stepper poms && python3 -m pytest stepper/tests/unit/test_cli.py stepper/tests/unit/test_run_tools.py -q`
Quick: `python3 -m pytest -q {changed:stepper/tests/unit/test_*.py}`
Acceptance: `python3 -m pytest plans/stepper-ui/acceptance -q`
Shared: `pyproject.toml, requirements.txt, stepper/cli.py`
Sensitive: `stepper/ui/security.py, stepper/ui/runs.py, stepper/ui/server.py, stepper/engine/reporter/run_report_reporter.py, .pyrepnix-baseline.json`
Rules: `CLAUDE.md, docs/statuses-and-exit-codes.md`
Story pages: `strict`
Story runs: `strict`
