# Changelog

All notable changes to Stepper are listed here, newest first. The format follows
[Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/), and the project follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- `stepper ui --open` in a project folder opened a server that was already running for a
  different folder, often one with no project at all, so the Flows page said "No Stepper
  project here". It now replaces that server with one for this project, unless the server is
  running flows, in which case it says so and leaves it. `/api/health` reports `busy`.

## [0.1.6] - 2026-12-16

### Added

- Live: click a step to see its own screenshot; click it again, or Back to latest, to follow
  the run again. The screenshot panel has a fixed height, opens full size on click, and Hide
  folds it away (the page remembers that).

## [0.1.5] - 2026-12-16

### Added

- `stepper init` writes a self-contained example flow, `hello_stepper`, with its own page, so a
  new project has something that passes in the first minute. The project README names it.
- `stepper install-browser` installs the browser Stepper drives, with no need to find the pipx
  environment's Python. `stepper init` offers to run it.
- The UI's Flows page shows a notice when the browser is missing, with an Install browser
  button that installs it and shows progress.
- `stepper --version` prints the installed version.
- A getting-started guide for a first install.
- This changelog, and a unit test that fails when it has no entry for the version in
  `pyproject.toml`.
- A clean-install check: a script and a CI job that build the wheel, install it in a fresh
  virtual environment with an empty home folder, run the example flow and start the UI.

### Changed

- The message a web run prints when the browser is missing now names `stepper install-browser`.

## [0.1.4] - 2026-12-16

### Fixed

- The macOS app serves the UI in the foreground. macOS ends every process an app started once
  the app exits, so the server used to die seconds after the browser tab opened. Run
  `stepper ui --install-launcher` again after upgrading.
- `stepper ui` and `stepper ui --open` stop a UI that another Stepper started before they serve
  or open. After a `pipx` upgrade an old server kept answering with its environment gone, and
  the page came up unstyled.

### Added

- `stepper ui --open --foreground` serves in-process when no UI is running.

## [0.1.3] - 2026-12-16

### Changed

- A design pass over the UI.
- `stepper ui --open` waits 60 seconds for a cold first start instead of 15.

## [0.1.2] - 2026-12-16

### Added

- `stepper ui`: a local web page with your flows, run reports, a run queue with live steps,
  schedules, run settings and delete buttons. It binds to 127.0.0.1 behind a per-launch token.
- `stepper schedule`: run flows on a timer started by the OS (launchd, crontab, Task Scheduler).
- `stepper delete` for run reports, screenshots and saved flows.
- Install instructions for `pipx`, and a UI smoke check in the publish workflow.

## [0.1.1] - 2026-12-14

### Added

- Publishing to PyPI through trusted publishing.
- Agent tools to run flows and read their reports.
- Phone-size runs, named screenshots and the `assert_layout` check.
- `stepper init <folder>` makes a project folder for your own sites, reports and artifacts.
  The first run says to install the browser.

### Changed

- The wheel ships the engine only. Your data lives in a project folder, never in
  site-packages.

## [0.1.0] - 2026-09-22

### Added

- The first version: JSON workflows on Playwright, a resolver cascade that finds elements by
  role, label, text and structure, selector healing, and reports with screenshots.
- A second domain, SQLite, alongside the browser one, and `{{name}}` values that resolve from
  the whole run context.
