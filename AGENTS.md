# Stepper Framework Contributor Guide

## Directory Structure

```
playwright-stepper-framework/
│
├── poms/                             # Pure Page Object Model layer — imports nothing from stepper/
│   ├── shared/                       # Shared across ALL sites
│   │   ├── base_page.py              # SharedBasePage — _interact, resolver helpers
│   │   ├── locator.py                # Locator value object (one element, every identifier)
│   │   ├── driver.py                 # PlaywrightDriver (IBrowserDriver impl)
│   │   ├── interfaces.py             # IBrowserDriver, IElementHandle, Delays
│   │   ├── config.py                 # the loader every site's config.py uses
│   │   ├── constants.py · diagnostics.py · performance.py
│   ├── openlibrary/                  # OpenLibrary POMs
│   ├── saucedemo/                    # SauceDemo POMs
│   ├── phptravels/                   # phpTravels POMs
│   ├── ti/                           # the-internet POMs
│   └── pathly/                       # Pathly Studio POMs
│
├── stepper/                          # The Automation Engine
│   ├── main.py                       # Entry point (python stepper/main.py)
│   ├── __main__.py · cli.py          # `python -m stepper`, subcommands (list, actions, run, validate,
│   │                                 #   book, blocks, schema, mcp, runs, init, ui, schedule, delete)
│   ├── run_settings.py               # run_settings.json: global + per-flow run settings,
│   │                                 #   merged for the UI and schedules (not `run`/MCP)
│   ├── run_compare.py                # `compare`: the page checks' problems of two saved runs, new / fixed / still there
│   ├── agent_api.py                  # book, find_blocks, make_step, validate_flow, save_flow,
│   │                                 #   list_flows, read_flow, run_flow, list_runs, read_run
│   ├── mcp_server.py                 # the same over MCP (stdio), plus view_screenshot
│   ├── book/                         # the Stepper book: chapters/*.md + recipes/*.json;
│   │                                 #   block, domain and type chapters are generated
│   ├── bootstrap/                    # Startup wiring
│   │   ├── discovery.py              # where domains, sites and workflows live — the only place
│   │   ├── infra.py                  # register_all_sites, build_resolver
│   │   ├── pipeline.py               # the run pipeline: RunConfig → prepare_run → execute
│   │   ├── project.py                # the user's project folder (stepper init, STEPPER_HOME):
│   │   │                             #   .env, sites/, reports/, artifacts/ — outside the package
│   │   ├── settings.py · reporting.py
│   ├── engine/                       # Core framework — imports no domain and no site
│   │   ├── interfaces.py             # ActionStrategy, StepConfig, StepResult, ExecutionContext
│   │   ├── params.py                 # Param + datatypes: the extra keys each action declares
│   │   ├── catalog.py                # blocks, conditions, JSON Schema, planner prompt — from the registry
│   │   ├── flowcheck.py              # param / rule / field / domain / when / parallel checks, as issues
│   │   ├── domain.py                 # Domain contract + registry (register_domain, get_domain)
│   │   ├── session.py                # SessionAdapter contract, NullSession, SessionSet
│   │   ├── actions/                  # basic / assertions / data / flow /
│   │   │                             #   subflow / measurement / accessibility / style / ai_look /
│   │   │                             #   seo / ai_ready (sharing _crawler.py),
│   │   │                             #   + factory; vendor/axe-core is third-party;
│   │   │                             #   strategies.py re-exports them all
│   │   ├── glue/                     # PageModule ABC + GlueAction base (was pages/)
│   │   ├── resolvers/                # Element resolution cascade
│   │   ├── healer/                   # Selector healing + heal_cache.py
│   │   ├── runner/                   # StepRunner, StepHook, when_eval
│   │   ├── planner/                  # Claude AI planner / JSON planner
│   │   ├── reporter/                 # Reporters + run report manager
│   │   ├── browser/human_behaviour.py  # part of the action contract (`behaviour=`)
│   │   ├── ai/                       # AI provider chain
│   │   └── transport.py              # shared HTTP transport
│   ├── domains/                      # Kinds of session a run acts on, one folder each
│   │   ├── web/                      # Browser or Electron-over-CDP: session, launch, hooks,
│   │   │                             #   conditions, anti_detection
│   │   ├── db/                       # SQLite, stdlib only
│   │   ├── http/                     # an app's HTTP API, stdlib only;
│   │   │                             #   fixtures/ serves a todo API locally, no network
│   │   ├── mac/                      # the user's Mac: AppleScript, real mouse events,
│   │   │                             #   Accessibility (docs/mac-domain.md)
│   │   └── noop/                     # no browser at all — keeps the engine honest
│   │                                 # each: register.py, session.py, actions.py, workflows/
│   ├── sites/                        # Apps on the web domain — glue wiring POMs into actions
│   │   ├── openlibrary/pages/
│   │   ├── saucedemo/pages/          # fixtures/ serves it locally, no network
│   │   ├── phptravels/pages/         # fixtures/ serves it locally, no network
│   │   ├── ti/                       # the-internet — generated from a crawl;
│   │   │                             #   fixtures/ serves it locally, no network
│   │   ├── pathly/                   # Pathly Studio — Electron, attached over CDP
│   │   └── */workflows/*.json        # Declarative workflow definitions
│   ├── ui/                           # `stepper ui` — the local web page (docs/ui.md); needs the `ui` extra
│   │   ├── app.py                    # Starlette app: pages, POST /runs, SSE /live/stream, /quit
│   │   ├── compare_view.py           # the Compare page's data: problems and pictures of two runs
│   │   ├── readiness_view.py         # a run page's "Search and AI readiness" section
│   │   ├── security.py               # LocalOnly middleware + CodeBook: host, cookie, origin, headers
│   │   ├── runs.py                   # RunQueue: starts, follows and stops runs, N at a time
│   │   ├── server.py                 # serve / --open / --stop and the ui.json state file
│   │   ├── launcher.py               # --install-launcher: macOS app, Linux entry, Windows shortcut
│   │   ├── templates/                # Jinja2 pages
│   │   └── static/                   # CSS, JS, icon
│   ├── schedules/                    # Flows on a timer, started by the OS (docs/schedules.md)
│   │   ├── store.py                  # schedules.json: validation, the one writer, next run, last result
│   │   ├── os_jobs.py                # launchd / crontab / Task Scheduler backends: install, uninstall
│   │   └── fire.py                   # run-now and the OS job's `fire`: run the flows, write last.json
│   ├── brightsky/                    # BrightSky verification adapter
│   └── tests/unit/                   # Unit suite — no browser, no network
│
├── examples/
│   └── plain_pom/                    # Reference: POMs driven with no engine, no resolver
│       ├── conftest.py
│       ├── flows.py
│       └── tests/test_openlibrary_flows.py
│
├── docs/
│   ├── getting-started.md            # Install, init, first run, the UI — for a new user
│   ├── adding-your-app.md            # Point Stepper at your own app — six files
│   ├── playwright-pitfalls.md        # Seven failure modes and their guards
│   ├── statuses-and-exit-codes.md    # What a run reports, and what CI can rely on
│   ├── compare-runs.md               # Before and after: what a change did to a page
│   ├── search-ai-readiness.md        # Can Google and AI assistants find and read a page
│   ├── mac-domain.md                 # The mac domain
│   ├── ui.md                         # The local web UI: install, security, launcher
│   └── state-of-the-stepper.md · universal-runner-plan.md · mixed-domain-plan.md
├── skywrights/                       # Plans, commands and repo notes for coding agents (the Skywrights section below)
├── scripts/
│   ├── download_models.py            # Pre-cache the ML models into stepper/models/
│   ├── clean_install_check.sh        # Build the wheel, install it in a fresh venv, run hello_stepper
│   └── purge-model-history.sh        # Strip the old vendored model from git history
├── .github/workflows/                # CI
├── pyproject.toml                    # Package + pytest config (unit suite is the default)
├── requirements.txt
├── ARCHITECTURE.md                   # Full architecture diagrams
├── CLAUDE.md                         # Claude Code import
└── AGENTS.md                         # This file
```

---

## Instruction Routing

Read the relevant rule file **before** making changes in that area:

| Area | Rule file |
|---|---|
| POM layer (locators, selectors, page interactions) | [.claude/rules/pom-layer.md](.claude/rules/pom-layer.md) |
| Glue layer (action wiring, resolver injection) | [.claude/rules/glue-layer.md](.claude/rules/glue-layer.md) |
| Element resolver cascade | [.claude/rules/resolver-cascade.md](.claude/rules/resolver-cascade.md) |
| Site-specific action reference tables | [.claude/rules/site-actions.md](.claude/rules/site-actions.md) |
| Three-layer contract + dependency direction | [.claude/rules/three-layer-contract.md](.claude/rules/three-layer-contract.md) |
| Design patterns used throughout the framework | [.claude/rules/design-patterns.md](.claude/rules/design-patterns.md) |
| Where a new site's files go (user's project vs. this repo) | [.claude/rules/where-a-site-goes.md](.claude/rules/where-a-site-goes.md) |
| Adding a new site end-to-end | [docs/adding-your-app.md](docs/adding-your-app.md) |
| Generating a site from a live crawl | `/discover-site` then `/generate-poms` |
| Playwright failure modes the POMs guard against | [docs/playwright-pitfalls.md](docs/playwright-pitfalls.md) |
| Step statuses, exit codes, what counts as failed | [docs/statuses-and-exit-codes.md](docs/statuses-and-exit-codes.md) |
| Comparing two runs (`stepper compare`) | [docs/compare-runs.md](docs/compare-runs.md) |
| Search and AI readiness (`assert_seo`, `assert_ai_ready`) | [docs/search-ai-readiness.md](docs/search-ai-readiness.md) |
| Running flows from a job queue (`stepper mcp --job`) | [docs/job-runners.md](docs/job-runners.md) |
| The local web UI (`stepper ui`) | [docs/ui.md](docs/ui.md) |
| Running flows on a schedule (`stepper schedule`) | [docs/schedules.md](docs/schedules.md) |
| Cutting a release (bump the version, merge, CI publishes) | [docs/releasing.md](docs/releasing.md) |
| Full architecture diagrams | [ARCHITECTURE.md](ARCHITECTURE.md) |

---

## Run Commands

```bash
# Unit suite — no browser, no network, no credentials. Start here.
pytest stepper/tests/unit/

# Stepper integration tests (real browser)
pytest stepper/tests/ --ignore=stepper/tests/unit

# Plain-POM example suite (real browser + OpenLibrary credentials)
cd examples/plain_pom && pytest tests/

# Installed-package basics: version, and the browser (no `playwright` on PATH needed)
stepper --version
stepper install-browser

# Prove the new-user path: builds the wheel, installs it in a fresh venv with an empty
# HOME, runs hello_stepper and starts the UI. Needs PyPI and a chromium.
bash scripts/clean_install_check.sh

# Discover what is available
python stepper/main.py list                  # every workflow, by site
python stepper/main.py actions --site sd     # what one site can do
python stepper/main.py --help                # all commands

# Run a workflow — by name, resolved across sites
python stepper/main.py run ol_smoke_test

# Show browser window (headless is the default)
python stepper/main.py run ol_smoke_test --show

# Check every workflow without launching a browser (exits 1 if any is invalid).
# Each line ends with the domains that workflow opens a session for. An `OK ?`
# marks a valid workflow whose domain is not ready on this machine — no browser,
# no credentials — which `run` refuses but `validate` only reports.
python stepper/main.py validate

# Build a flow from blocks instead of writing JSON from memory. Block, domain
# and type chapters are generated from the code; `validate --json` gives each
# issue a path, a code, a fix and did_you_mean. `mcp` serves the same tools.
python stepper/main.py book start-here
python stepper/main.py blocks add to cart --domain web
python stepper/main.py book sd_checkout
python stepper/main.py validate --json sd_happy_path
python -m stepper mcp                        # needs pip install -e '.[mcp]'
python -m stepper mcp --job                  # for a job queue's worker: docs/job-runners.md

# The local web UI: flows, run reports, a run queue with live steps. Binds
# 127.0.0.1 behind a per-launch token (docs/ui.md); needs pip install -e '.[ui]'.
python stepper/main.py ui                    # serve and open the browser
python stepper/main.py ui --open             # open it, starting one in the background if needed
python stepper/main.py ui --stop             # stop it
python stepper/main.py ui --port 8765 --max-parallel 2 --no-browser
python stepper/main.py ui --install-launcher    # a "Stepper" app; --uninstall-launcher removes it

# The security gate (ruff + bandit); new findings fail it, baseline in .pyrepnix-baseline.json.
# Run it locally before a PR: CI does not run it yet.
pyrepnix check

# What ran, and why it failed. Every run writes reports/<run_id>/ — summary,
# results, step_timings, metadata, screenshots/ and logs/run.log. `runs` reads
# it back; over MCP an agent uses run_flow, read_run and view_screenshot to go
# build → run → read the failure → fix without a person.
python stepper/main.py runs --flow sd_happy_path
python stepper/main.py runs <run_id>
python stepper/main.py list --json --site sd

# Run flows on a timer, started by the OS (launchd, crontab, Task Scheduler), with
# Stepper closed. Needs a project folder. docs/schedules.md
python stepper/main.py schedule add --flow db_smoke --daily 09:00
python stepper/main.py schedule add --flow db_smoke --weekly mon,fri --at 07:30
python stepper/main.py schedule list                # next run and last result
python stepper/main.py schedule run-now <id>        # run its flows now
python stepper/main.py schedule pause <id>          # also: resume, remove

# Delete a run report, one screenshot, or a flow you saved. Refuses a running run,
# a shipped flow and a flow a schedule uses. Asks first at a terminal; --yes skips it.
python stepper/main.py delete run <run_id> --yes
python stepper/main.py delete screenshot <run_id> cart.png --yes
python stepper/main.py delete flow my_flow --yes

# A browser session and a SQLite connection in one run, sharing one context.
# No network and no credentials — the page is a checked-in file:// fixture.
python stepper/main.py run db_web_mixed \
  --vars "{\"page_url\": \"file://$PWD/stepper/domains/db/fixtures/inventory.html\"}"

# The same domain with no browser at all
python stepper/main.py run db_smoke

# An app's API, checked with no browser. The http domain starts nothing: point
# STEPPER_HTTP_BASE_URL at a running app. The fixture is a stdlib todo API.
python stepper/domains/http/fixtures/server.py --port 8096 &
STEPPER_HTTP_BASE_URL=http://127.0.0.1:8096 python stepper/main.py run http_smoke

# Watch the healer work on deliberately broken selectors. No API key needed:
# each broken element is a clear winner (the best match on the page, suits the
# action, leads every other candidate by >= 0.25), which heals with no provider call. CI runs this
# keyless against the fixtures and requires all 3 to heal. --no-heal-cache is what makes it a measurement
# rather than a replay of the committed heal_cache.json.
python stepper/main.py run sd_heal_test --heal 2 --no-heal-cache --show

# The eight the-internet flows, against checked-in fixtures on loopback. No
# network and no credentials — the live host is denied by this environment's
# egress policy, which is why six of the eight had never run at all.
python stepper/sites/ti/fixtures/server.py --port 8099 &
TI_BASE_URL=http://127.0.0.1:8099 python stepper/main.py run hover_over_elements_to_reveal_hidden_text

# The phpTravels booking flow, against checked-in fixtures on loopback. Its one
# workflow had never run before these existed — the host is denied here and the
# site had no CI step at all.
python stepper/sites/phptravels/fixtures/server.py --port 8098 &
PHPTRAVELS_BASE_URL=http://127.0.0.1:8098 \
PHPTRAVELS_EMAIL=user@phptravels.com PHPTRAVELS_PASSWORD=demouser \
    python stepper/main.py run hotel_booking

# The SauceDemo flows, against checked-in fixtures on loopback. Both knobs:
# SAUCEDEMO_BASE_URL for the POMs, base_url for the engine-level steps.
python stepper/sites/saucedemo/fixtures/server.py --port 8097 &
SAUCEDEMO_BASE_URL=http://127.0.0.1:8097 python stepper/main.py run sd_happy_path \
    --vars '{"base_url": "http://127.0.0.1:8097"}'

# Keep screenshots only for failed or healed steps, slow the browser down. The UI's
# Settings page and Run settings dialog set these per flow or per run
# (run_settings.json in the project; docs/ui.md#run-settings).
python stepper/main.py run <workflow> --screenshots failures --slow-mo 250

# Run at phone size, keep named screenshots, and fail on layout violations.
# `--viewport` is the same as STEPPER_VIEWPORT; `@mobile` adds touch + a mobile
# viewport. `web_screenshot` saves <name>.png under the run's screenshots folder;
# `assert_layout` measures the DOM (stepper/engine/actions/layout_probes.js) and
# lists every violation. `python stepper/main.py book recipe/web_layout_check`.
python stepper/main.py run <workflow> --viewport 390x844@mobile

# The same flow at several sizes, with one result line and one report per size; exits 1 if
# any size failed. It really runs once per size, so use a flow that only looks at pages.
python stepper/main.py run <workflow> --viewports phone,tablet,desktop

# What a change did to the pages: run the same checks on the old and the new version, then
# compare. One id of a --viewports run brings all its sizes. Exits 1 on a new problem, 2 when
# something was not compared. docs/compare-runs.md
python stepper/main.py compare <run_id_before> <run_id_after>

# Fail a flow on accessibility violations (WCAG 2.2 AA): `assert_accessible` runs the
# vendored axe-core in the page, with no network. Items it cannot decide are in the
# step's output as `needs_review`. The recipe shows it:
python stepper/main.py book recipe/web_accessibility_check

# Hold a page to the project's own fonts, text sizes and spacing: `assert_style` compares
# computed styles with style_rules.json in the project folder. `"suggest": true` drafts that
# file from the page. The recipe shows both:
python stepper/main.py book recipe/web_style_check

# Score how much a page looks and reads like generic AI output, with the reasons:
# `check_ai_look`. It only reports, unless the flow sets `max_score`:
python stepper/main.py book recipe/web_ai_look_check

# Check that search engines and AI assistants can find and read a public page: `assert_seo`
# and `assert_ai_ready` ask the server for it again with no cookies, as a crawler does.
# docs/search-ai-readiness.md. The recipe shows both:
python stepper/main.py book recipe/web_search_ready_check

# Drive a running Electron app instead of launching a browser. Still the web
# domain — same actions, same POMs, same resolver cascade; only the page's
# source differs. Start Electron with --remote-debugging-port=<port> first;
# nothing here launches it. The refusal below is armed by STEPPER_ELECTRON_CDP_PORT:
# set, with nothing listening, `run` stops at plan time; unset, preflight has nothing
# to check and the run launches an ordinary browser that is not Pathly.
STEPPER_ELECTRON_CDP_PORT=9222 python stepper/main.py run <workflow>

# Run against a browser Playwright did not download for itself. Needed when the
# machine ships a prebuilt chromium of a different revision than the pinned
# playwright expects — the launch otherwise dies asking for `playwright install`.
# requirements.txt pins the matching version; this is the escape hatch.
BROWSER_EXECUTABLE_PATH=/opt/pw-browsers/chromium python stepper/main.py run ol_smoke_test
```

Installed from the wheel, Stepper is the engine only — `stepper.sites.*` is
not packaged (`pyproject.toml`), and the user's data lives in a project folder
(`stepper init <folder>`, found via `STEPPER_HOME` or a `stepper.toml` at or
above cwd). With no project configured, runs in a source checkout generate
reports under stepper/reports/ when they run.

All three entry points land in the same `main()`:

```bash
python stepper/main.py list     # as documented throughout
python -m stepper list
stepper list                    # console script, after `pip install -e .`
```

The pre-subcommand form (`--workflow <path>`) still works and prints a one-line
note pointing at the new spelling.

---

## Adding a New Site (quick reference)

Full walkthrough with working code for all six files:
**[docs/adding-your-app.md](docs/adding-your-app.md)**.

**A user's app goes in their project folder** (`<project>/sites/<site>/`, with
`poms/`, `pages/`, `register.py`, `workflows/` inside it and relative imports),
never into this repository. The steps below are the in-repo layout, for demo
sites shipped with Stepper. Decide first: [where-a-site-goes.md](.claude/rules/where-a-site-goes.md).

1. `poms/<site>/pages/base_page.py` — inherit `SharedBasePage`
2. Add POM files — every interactive locator a `Locator` object (see [pom-layer rules](.claude/rules/pom-layer.md))
3. `stepper/sites/<site>/pages/` — one glue file per logical group
4. Build POMs via `self._build_pom(..., page=page, resolver=resolver, behaviour=behaviour)` (see [glue-layer rules](.claude/rules/glue-layer.md))
5. Register actions in each PageModule's `register(registry)` classmethod
6. Wire that PageModule into `stepper/sites/<site>/register.py`
7. Declare each action's `params` — `test_action_params_declared.py` fails without them

<!-- skywrights: start -->
## Skywrights

Before you start one of these jobs, run `skywrights get NAME` and follow what it prints:
  plan             before you change code
  plan/migration   when stored data or a file format changes, also in a small fix
  build            when the plan is approved
  debug            when a fix didn't work, or you don't know why something fails
  review           when finished work needs a check by someone who didn't write it
  review/security  when it touches sign-in, permissions, payments, secrets, a new package or input from outside
  po               when it's unclear what the user should get
  designer         when it's unclear how a screen should look or what it should say
  architect        when it's unclear how to build it, or the choice is hard to undo
  agents           when one agent alone may miss something, or is stuck
  agents/flows     to pick a flow: quick fix, unclear change, large feature, stuck bug, risky change
  brain            what this repo knows: read before you plan or debug, write when you learn
  brain/retro      when a change is finished: lessons and one eval file
  tools            when a tool would answer faster than reading the code
Keep every test and check as strict as you found it. Do not special-case tests to make them pass.
Never merge a pull request or approve a plan yourself.
Ask the person about scope, cost, secrets and anything outside this repo.
None of these fits? `skywrights search WORDS`, 1 to 3 words for the kind of problem.
Finished? `skywrights check`

No `skywrights` command here? Use `uvx skywrights@1.1.0` instead.
<!-- skywrights: end -->
