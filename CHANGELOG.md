# Changelog

All notable changes to Stepper are listed here, newest first. The format follows
[Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/), and the project follows
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **`assert_seo`: can Google find this page?** It fails when a public page answers with an error, is
  hidden by a `noindex` or `robots.txt`, has no title, a missing or wrong canonical link, a broken
  `robots.txt` or links a crawler cannot follow. The description, the title's length and language
  links are advice and never fail the step. Each problem says how to fix it.
- **`assert_ai_ready`: can AI assistants read this page?** It fails when `robots.txt` blocks a crawler
  that feeds the search answers of ChatGPT, Claude or Perplexity, or when most of the main text is
  missing before JavaScript runs. Headings and structured data are advice.
- **A "Search and AI readiness" section on a run's page**, with what fails, the advice and how to fix
  each. `stepper compare` and the Compare page show what a change broke or fixed, such as a page that
  is now hidden from Google. See [docs/search-ai-readiness.md](docs/search-ai-readiness.md).
- **Protected mode for reads: `stepper run NAME --approved FILE`.** One file names the flows that
  may run, their steps and the one address they may call. Only `GET` and `HEAD` requests and
  checks of the answers are allowed. Anything else is refused before a request is sent, no code
  or `.env` of a project is loaded, one run goes at a time, and the app's answers stay out of
  the report. See [docs/protected-mode.md](docs/protected-mode.md).
- **`stepper mcp --approved FILE` serves those flows** to an agent or a job queue with three tools:
  `list_flows`, `run_flow` and `read_run`. A client chooses a flow by name and nothing more. If
  the file changes, runs are refused until the server is restarted.

## [0.4.0] - 2026-12-27

### Added

- **Edit a flow in `stepper ui`.** A flow's page has an **Edit** button that opens its JSON for
  typing, with Undo, Redo, a check as you type that names the line or the step at fault, and Save.
  A flow that ships with Stepper opens as **Edit a copy** and is saved into your project. Saving
  never runs the flow. Secrets stay hidden until you press Show hidden values, and are kept.
- **An actions panel beside the flow editor.** Search the actions, fill one in as a form and add it
  as a step at the place you choose, or click a step to change or remove it. A mistake is shown at
  its field, and the panel collapses to a strip.
- `agent_api.change_flow` inserts, replaces or removes one step of a flow, nested steps included,
  and answers the new flow with that step's issues. It writes no file.
- `read_flow` answers the file's `version` and whether it is your `own`; `save_flow` takes
  `expected_version` and refuses to replace a file that changed since it was read.
- **`stepper compare BEFORE AFTER`: what a change did to a page.** It subtracts the problems an
  older run's `assert_layout`, `assert_accessible` and `assert_style` already had, and lists what
  is new, fixed and could not be compared, screen size by screen size. One run id of a
  `run --viewports` stands for all its sizes. Exits 1 on a new problem. See
  [docs/compare-runs.md](docs/compare-runs.md).
- **Four more layout rules, run only when a flow names them** in `assert_layout`'s `checks`:
  `row-heights`, `covered-control`, `cut-off-control` and `controls-overlap`. `assert_style` can
  hold buttons and fields to a list of `control_heights`. A flow that names none of them gets
  the same result as before.
- **A Compare page in the UI.** Two runs of one flow, with the pictures side by side at each
  size, problems boxed where they are, and a click to swap the two. It saves as one HTML file.
- **Three screen sizes in one click.** Run settings in the UI offers "Phone, tablet and desktop",
  which runs the flow at each size and gives the Compare page one set. The Compare page's list
  now says each run's screen size, and shows a set as failed when any of its sizes failed.
- **Ask again when an answer was lost.** `run_flow` takes a `request_id` you choose. The same id runs
  the flow once: sent again it answers with the first run's report and `repeated: true`, or refuses
  when that run is still going or did not finish. `read_run(request_id=...)` finds the run too, and
  says whether it is still `running`. See [docs/job-runners.md](docs/job-runners.md).

### Changed

- **`stepper mcp --job`: a run that left an incomplete report is a tool error**, like one that timed
  out, and so is a run that exited with an error although no step in its report failed. Both used to
  be a normal answer. A queue that retries failed jobs will now retry these.
- `save_flow` swaps the new file into place, so a crash cannot leave half a flow, and refuses a flow
  that still holds the mask a secret is shown as.

### Fixed

- **A session that fails while starting no longer leaves anything running.** When a browser launched
  but its context or page could not be made, the browser and Playwright stayed open. They are now
  closed, and the run still reports the first error.
- `stepper ui`: a switched-off Run button has readable text, and the step you pick in the flow JSON
  is one flat tint with no bar at its left edge.
- **A run that lost part of its evidence is no longer reported as passed.** When fewer steps were
  recorded than the run counted or planned, and none failed, `stepper runs`, the UI and the agent
  tools now say `incomplete`. Older reports are read the same way.
- **A run that was killed, or failed after its last step, no longer reads as passed.** A run now
  writes `finished.json` last, once its browser or connection is closed. Without it, or when
  something such as closing the browser failed, the run is `incomplete`, and the new `problem` says
  why. Older reports need no `finished.json`.
- **One damaged report file no longer breaks the list of runs.** That run reads `incomplete` and the
  others are listed as usual. A step with no known status is never counted as passed.
- **"The run did not start" now means that no step ran.** A run started by `run_flow` or the UI that
  cannot save the tag it is found by stops before its first step. It used to run unseen.
- **A run that is told to stop closes itself.** After SIGTERM or Ctrl-C, or at the time limit of
  `run_flow`, a run starts no new step, closes its browser and says in its report that it was
  stopped. It used to be cut off with no summary. One that is stuck is ended by force after 5
  seconds with everything it started. `stepper run` exits with 143 after SIGTERM.
- **A run stops when nobody waits for it any more.** Cancelling an agent's `run_flow` call, closing
  the connection, or killing the server or the UI used to leave the run going, clicks included.
  Now it stops as described above. **What this changes:** a dropped connection stops a run that
  would have finished, and the same `request_id` is then refused. Python code that calls
  `start_run` must keep the `process` it answers with: letting go of it stops the run.
- Stop in `stepper ui` lets a run close its browser and finish its report before it is ended.
- `run_flow` no longer holds everything a run prints in memory, only the end of it.

## [0.3.4] - 2026-12-24

### Added

- **`assert_visible` can check that an element is in view**: `"extra": {"in_view": true}` fails when
  the element is on the page but scrolled out of the window, or out of a scrolling panel. It waits
  up to `timeout_s` (5) for a scroll to arrive; `min_ratio` (0.95) is how much of it must show.
  Without `in_view` nothing changes.

### Fixed

- `stepper ui`: clicking a step on a flow's page, or **Show in flow** on a run report, scrolls the
  JSON to that step. It used to stop well past it, with the step out of view. On a phone the page
  now moves down to the JSON as well.

## [0.3.3] - 2026-12-24

### Changed

- **The local UI drops two looks that read as AI-generated.** Flow, run and live cards no longer
  have a coloured line along the top or left edge, and neither does an open or failed step: the
  status badge says it, and a failed card keeps its red edge all round. Section labels and table
  headings are in sentence case instead of small spaced-out capitals.

### Fixed

- **`check_ai_look` finds a coloured line on any side of a rounded box**, however it is drawn: a
  border, an inset shadow, a `::before` or `::after` strip, or an empty element along the edge.
  It used to see only left and right borders, and scored Stepper's own cards as clean. An icon on
  a button no longer makes a card count as an icon card.
- The Live link's spoken name matches its text while runs are active (`label-content-name-mismatch`).

## [0.3.2] - 2026-12-24

### Changed
- `stepper ui`: the browser message on the Flows page says what the browser is for, shows a
  progress bar while it downloads, and keeps the installer's log in a closed box that wraps.
  Before, the raw log ran past the edge of the message.

### Added
- `stepper ui`: a Dismiss button on the "Browser installed" message, which used to stay until
  the UI restarted.

## [0.3.1] - 2026-12-24

### Fixed

- **`assert_layout` no longer fails a page for having two menus.** `nav-landmark` accepts any
  number of `<nav>` landmarks as long as each has its own name (`aria-label` or
  `aria-labelledby`), as WCAG does. It still fails a page with no menu, with unnamed or
  same-named menus, or without exactly one `<main>`. On a phone, `phone-nav` and
  `no-permanent-drawer-on-phone` look at the main
  menu only, not at one in the page's content or footer.
- **The local UI, checked with Stepper's own page checks.** A long flow name wraps instead of being cut
  off, and no longer makes Flows or Reports scroll sideways. The links to failing flows are tall
  enough to tap. On a run report, the Status column stays in view on a tablet and the error line
  shows up to four lines. Every margin, padding and gap in the stylesheet is now a multiple of
  4px, and every text size comes from the scale; `test_ui_spacing.py` keeps it that way.

## [0.3.0] - 2026-12-24

A minor release: four new checks for how a page looks and reads, and a new look for the local UI.
Nothing existing changes how it behaves.

### Added

- **Accessibility checks: `assert_accessible`.** A step that runs axe-core 4.14.1 in the page
  and fails on every WCAG 2.2 AA violation it finds (contrast, labels, alt text, ARIA, page
  language), with the element, the reason and a link to the fix. Visible iframes are checked
  too. What axe cannot decide is listed as `needs_review` and does not fail the step. axe-core
  is bundled unmodified under MPL-2.0, so the check needs no network and no API key.
  `stepper book recipe/web_accessibility_check`.
- **One command, several screen sizes: `run <flow> --viewports phone,tablet,desktop`.** The flow
  runs once per size (390x844@mobile, 768x1024@mobile, 1440x900, or your own `WxH[@mobile]`),
  each in a fresh browser context, and ends with one line and one report per size. A size that
  fails does not stop the others, and any failure makes the command exit 1. Works with `--data`
  and `--ci`; the flow gets a `screen_size` variable.
- **Your own style rules: `assert_style`.** A step that compares the page's fonts, text sizes,
  margins, paddings and gaps with `style_rules.json` in your project, with values per screen size
  where you want them. It names each value that breaks a rule, how many elements use it and where.
  `"suggest": true` drafts the file from a page as it is today, without touching your own rules.
  `stepper book recipe/web_style_check`.
- **Does the page look AI-made: `check_ai_look`.** A step that scores a page from 0 to 100 on the
  signs people read as generic AI output (a coloured line on one side of a rounded box, purple
  gradients, gradient text, emoji as icons, rows of icon cards, glows, stock phrases, placeholder
  text) and names each sign, its points and where it is. It only reports, unless you set
  `max_score`. No model, no network. `stepper book recipe/web_ai_look_check`.

### Changed

- **The local UI has the Sky Studio colours, style and icon (#82).**

## [0.2.1] - 2026-12-21

A patch release. The engine's code is unchanged from 0.2.0; this release carries the
contributor docs and agent skills that ship in the source tree, and automatic releases.

### Changed

- **The site skills scaffold a user's app in their project folder (#80).** `/new-site`,
  `/generate-poms`, `/new-action` and `/discover-site` used to write every site into
  Stepper's own `poms/` and `stepper/sites/`. They now find the project folder
  (`STEPPER_HOME` or a `stepper.toml`) and write to `<project>/sites/<site>/` with relative
  imports; the in-repo layout is only for the demo sites shipped with Stepper. The rule is
  in `.claude/rules/where-a-site-goes.md`, and `docs/adding-your-app.md` points to it.

### Added

- **Releases publish themselves.** When CI passes on a push to `main` and the version in
  `pyproject.toml` has no tag yet, `publish.yml` creates the GitHub release from this
  CHANGELOG and publishes it to PyPI, behind the same CI gate as before. A merge that does
  not bump the version releases nothing; a release made by hand still works.
  [docs/releasing.md](docs/releasing.md).

### Fixed

- The UI's Reports banner test failed on any day more than a week after its fixture runs;
  it now pins the date (#80).

## [0.2.0] - 2026-12-17

A minor release: `paginate` now reports a failed extraction as a failed step, which can turn
a previously green run red. See **Changed** for the migration.

### Changed

- **`paginate` fails when a page's extraction fails.** It used to stop and pass, so
  an empty crawl and a broken selector looked the same. A page whose extraction passes
  with no items still ends the crawl and passes; the crawl now stops at that page
  instead of trying the next one. The error names the page, and `paginated_data` keeps
  the items of the pages before it. **Migration:** a flow whose page after the last has
  no matching elements at all failed silently before and fails now; set
  `extract_config.allow_empty: true` on it.

- **Guards fail closed (#77).** A `when:` that is malformed or raises while it is evaluated
  fails the guarded step before it dispatches, at the top level and inside `for_each_item`,
  `ensure_login` and `parallel`. It used to be able to run the step anyway.
- **`measure_performance` fails above its threshold (#77)**, as documented.
- **Form values are masked (#77)** in logs, errors, CI summaries and run reports.
- **A run's report belongs to that run (#77).** Concurrent runs of the same workflow each
  get their own report, an unreadable or malformed historical summary is skipped with a
  warning instead of breaking the aggregate, and a data-driven run's row failures are
  counted in its summary.
- **Live OpenLibrary tests that change a reading list need a disposable account (#77):** set
  `STEPPER_DISPOSABLE_OPENLIBRARY=1` only for such an account.

### Added

- The publish workflow verifies a successful CI push run on `main` for the exact release
  commit before it builds (#77).
- CI runs the unit suite on a real Windows runner, and the release gate requires that job
  alongside Unit Tests, Integration Tests and Clean Install. Three archive tests run only
  there: a directory junction, an ACL-denied summary and a summary held open by another
  process.

### Fixed

- `paginate` with `next_url_pattern` could not run from a workflow: the runner treated
  its `{{page_num}}` as an unresolved context reference and failed the step before it
  started. Other `{{name}}` references in the step still resolve from the context.
- `stepper run` on a workflow that fails validation (a malformed `when:`, an unknown action)
  printed a Python traceback. It now prints one `error:` line naming each bad step, and
  still exits 1 with nothing run.
- Static analysis: `--allure-serve` no longer crashes with `FileNotFoundError` when
  `allure` is missing, the mac domain calls `osascript` and `screencapture` by absolute
  path, and two swallowed exceptions are logged. `pyrepnix check` reports no new
  findings; [docs/static-analysis.md](docs/static-analysis.md) lists every finding.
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
