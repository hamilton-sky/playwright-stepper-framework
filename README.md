# Stepper Framework

A JSON-driven automation engine in Python, built on Playwright but no longer bound to it.

Workflows are declarative: a JSON file names *what* to do, the engine decides *how* to run
it — retries, conditional branching, context passing, parallelism and reporting — and a
three-layer architecture keeps every CSS selector in the page-object layer, out of both the
engine and the JSON.

Each action declares the **domain** it acts on, and the engine hands it that domain's
session. For the browser sites that is a Playwright `Page` — launched, or attached to a
running Electron app over CDP; for the `db` domain it is a `sqlite3.Connection`; for
the `http` domain it is a client for your app's API. One
workflow can use both: a step can read a value off a rendered page and a later step can
assert it through SQL, sharing one context and one report.

When a selector breaks, the resolver cascade and the self-healing pipeline try to find the
element anyway, escalating from free local strategies to paid AI only when they have to.

And a step that did not do its job says so. That sounds like table stakes; it is the thing
most of this codebase's own bugs turned out to be — see
**[a green step means it happened](#a-green-step-means-it-happened)**.

```mermaid
flowchart LR
    A["<b>JSON Workflow</b><br/>WHAT to do"] --> B["<b>Stepper Engine</b><br/>HOW to run it"]
    B --> W["<b>web</b><br/>POM layer → Playwright"]
    B --> D["<b>db</b><br/>sqlite3 connection"]
    B --> H["<b>http</b><br/>your app's API"]
    B --> X["<b>your domain</b><br/>AWS, a queue"]

    style A fill:#e8f0fe,stroke:#4285f4,color:#111
    style B fill:#e6f4ea,stroke:#34a853,color:#111
    style W fill:#fef7e0,stroke:#fbbc04,color:#111
    style D fill:#fef7e0,stroke:#fbbc04,color:#111
    style H fill:#fef7e0,stroke:#fbbc04,color:#111
    style X fill:#f1f3f4,stroke:#9aa0a6,stroke-dasharray:4 3,color:#111
```

The engine holds no browser. Per step it asks the action which **domain** it acts
on and hands it that domain's session — a Playwright `Page`, a `sqlite3`
connection, whatever a domain you add opens. Sessions open on first use, so a
workflow with no browser steps never launches one.

**New here?** Follow **[docs/getting-started.md](docs/getting-started.md)**: install,
`stepper init`, `stepper install-browser`, a first passing run and the UI. Releases are
listed in [CHANGELOG.md](CHANGELOG.md); `stepper --version` prints the one you have.

---

## Quick Start

```bash
# 1. Install — the exact pins CI uses
pip install -r requirements.txt
playwright install chromium
#    …or as a package, choosing extras: visual (numpy, Pillow for
#    visual_compare), semantic (MiniLM), ai (AI pick + planner), test, or all
#    pip install -e ".[all]"

#    Optional: pre-cache the ML models used by the semantic resolver and the
#    healer. Both fall back to downloading on first use, so this is only needed
#    to warm the cache ahead of time or to run offline.
python scripts/download_models.py

# 2. Verify the install — no browser, no network, no credentials
pytest stepper/tests/unit/

# 3. See what there is to run
python stepper/main.py list

# 4. Run something now. No account, no API key, nothing to sign up for:
#    the page is a checked-in fixture served on loopback.
python stepper/sites/ti/fixtures/server.py --port 8099 &
TI_BASE_URL=http://127.0.0.1:8099 python stepper/main.py run log_in_and_view_the_secure_area

# 5. Only when you want the live demo sites — .env belongs at the repo root,
#    where both the engine and the examples look for it first
cp stepper/.env.example .env
#    Fill in OPENLIBRARY_USERNAME / OPENLIBRARY_PASSWORD, plus at least one of
#    GROQ_API_KEY / GEMINI_API_KEY / ANTHROPIC_API_KEY if you want AI resolution.
python stepper/main.py run sd_happy_path
```

### Installed as a package: your project folder

The package is the engine only: the web, db, http, mac and noop domains, the
book and the MCP tools. The example sites in this repo (SauceDemo, OpenLibrary,
the-internet, phpTravels, Pathly) are not installed; they stay here as demos
and as what CI runs.

Everything that is yours lives in a **project folder**, never inside the package:

```bash
pip install "playwright-stepper-framework[all] @ git+https://github.com/hamilton-sky/playwright-stepper-framework"
stepper --version

stepper init ~/my-tests        # or just `stepper run …` at a terminal: it offers to make one
stepper install-browser        # once per machine; `init` offers it too (--browser / --no-browser)
cd ~/my-tests
stepper run hello_stepper
```

```
my-tests/
├── stepper.toml        # marks the folder; Stepper finds it at or above the current directory
├── .env                # your logins and keys (git-ignored)
├── sites/<app>/        # your own apps: register.py, pages/, config.py, workflows/
├── domains/<name>/workflows/   # flows for a built-in domain (db, http, …)
├── reports/<run>/      # summary, results, screenshots/, logs/run.log
└── artifacts/<site>/   # performance output, baselines, the db domain's stepper.db
```

`STEPPER_HOME=/path/to/my-tests` points at the folder from anywhere — that is
how an MCP client launches `stepper mcp` for a project. `save_flow` writes into
the project, and `run_flow`, `list_runs` and `read_run` use its `reports/`.
A source checkout with no project folder keeps the layout described in the rest
of this README. See [docs/adding-your-app.md](docs/adding-your-app.md#in-a-project-folder)
for a site in a project folder.

**13 of the 31 workflows need no account, no API key and no network** — every
the-internet flow, the phpTravels booking flow, both database workflows, the
API one and the no-browser one. Two of them (`noop_smoke`, `db_smoke`) run bare. The other eleven
each want one line of local setup, and the commands here show it: a fixture
server on loopback for the-internet, phpTravels and `http_smoke`, a `--vars` page path for
`db_web_mixed`, and two fixture credentials — not anyone's account — for
`hotel_booking`. They are what CI runs on every push, and what to reach for when
you want to see the engine work before deciding whether to wire up your own app.
See [Running without a network](#running-without-a-network).

The sites here are demos. To drive your own app, see
**[docs/adding-your-app.md](docs/adding-your-app.md)** — six files, no edits to
anything that already exists.

### Commands

| Command | What it does |
|---|---|
| `init [FOLDER]` | Make a project folder for your logins, flows, sites and reports |
| `run WORKFLOW` | Run a workflow, or `--task` to plan one from natural language |
| `list` | Every workflow on disk, grouped by site, with step counts. `--json` adds validity, readiness and last run |
| `actions` | Every registered action and what it does |
| `validate` | Check workflows without launching a browser — exits 1 if any is invalid. `--json` for machine-readable issues, `-` for stdin |
| `book [CHAPTER]` | The Stepper book: rules, every block, domain, type and recipe |
| `blocks [WORDS]` | Search the blocks a step can use (`--domain db`, `--component saucedemo`) |
| `schema` | The block catalog, a JSON Schema (`--format json-schema`) or the planner prompt (`--format prompt`) |
| `mcp` | Serve the flow-building and run tools over MCP (stdio) |
| `runs [RUN_ID]` | Past runs (`--flow`, `--status`), or one run's report; `--json` for an agent |
| `heal apply WORKFLOW` | Review and apply the healer's selector fixes |
| `ui` | Serve a local web page to browse flows, read reports and start runs (needs the `ui` extra) |

`python stepper/main.py <command> --help` explains one command's options.

Useful `run` flags: `--show` (headed browser), `--video`, `--allure-serve`, `--ci`,
`--vars '{"query":"Dune"}'`, `--data <testdata.json>`, `--heal N`,
`--no-heal-cache` (resolve every heal through the cascade instead of replaying
`heal_cache.json` — what you want when measuring what the healer can actually do).

Workflows are referred to by name — `sd_happy_path` resolves across all sites, and
full paths still work anywhere a name is accepted. The older flag-only form
(`--workflow <path>`) also still works, with a one-line note pointing at the new
spelling.

### The UI

```bash
pipx install 'playwright-stepper-framework[ui]'  # once (or pip install, inside a venv)
stepper ui                                       # serve and open the page
stepper ui --install-launcher                    # add a "Stepper" app you can click
```

Run the last two inside your project folder (`stepper init` makes one): the UI
and the app serve the project they were started in. pipx puts `stepper` on your
PATH in its own environment, so it works from any terminal with nothing to
activate. A new machine also needs a browser once: run `stepper install-browser`
(or press **Install browser** on the Flows page). To update later:
`pipx upgrade playwright-stepper-framework`, then run `stepper ui --stop` so the
next start uses the new version.

Browse flows, read run reports and start runs from a page only this machine can
reach, behind a one-time sign-in. See **[docs/ui.md](docs/ui.md)**.

---

## Three-Layer Architecture

```
  Layer         Location                      Responsibility
  ────────────  ────────────────────────────  ──────────────────────────────────────────
  Flow (JSON)   stepper/sites/*/workflows/    Order, conditions, variables.
                stepper/domains/*/workflows/  No selectors. No imperative logic.

  Glue          stepper/sites/*/pages/        Wraps a POM into a named Stepper action.
                                              One action, one job.
                                              Injects page=, resolver=, behaviour=.

  POM           poms/*/pages/                 Selectors + raw page interactions only.
                                              No flow logic. No credentials.
                                              Interactive locators are Locator objects.
```

**Dependency direction is one-way: Flow → Glue → POM. Never reversed.**

Every element identifier lives in a `Locator` value object inside a POM's `Locators` inner
class. Workflow JSON contains action names and parameters only — never a CSS selector.

Full diagrams: [ARCHITECTURE.md](ARCHITECTURE.md).
Where things stand: [docs/state-of-the-stepper.md](docs/state-of-the-stepper.md).
Layer rules: [.claude/rules/three-layer-contract.md](.claude/rules/three-layer-contract.md).

---

## Domains — one run, several kinds of step

The three layers say *where code lives*. A **domain** says *what a step acts on*,
and it is the axis that makes this more than a Playwright wrapper.

```
  ┌────────────────────────────────────────────────────────────┐
  │  StepRunner — steps, results, retry, healing, observers    │
  │  knows nothing about browsers, pages or selectors          │
  └──────────────────────────┬─────────────────────────────────┘
                             │ per step: which domain?
     ┌────────────┬────────────┼────────────┬────────────┐
     ▼            ▼            ▼            ▼            ▼
 ┌────────┐  ┌──────────┐  ┌────────┐  ┌─────────┐  ┌────────┐
 │  web   │  │    db    │  │  http  │  │   mac   │  │  noop  │
 │  Page  │  │Connection│  │ client │  │ the Mac │  │ object │
 └────────┘  └──────────┘  └────────┘  └─────────┘  └────────┘
```

### One workflow, two domains

This is the whole point, so here it is as a file rather than a claim. A browser
step reads a value off a rendered page, a database step writes it, and a later
browser step is gated on what the database says — one `ExecutionContext`, one
report, two sessions open at once:

```json
{
  "steps": [
    { "action": "navigate", "description": "web: open the page",
      "url": "{{page_url}}" },

    { "action": "store", "description": "web: read the count off the page",
      "element": { "id": "item-count" }, "extra": { "key": "on_hand" } },

    { "action": "db_execute", "description": "db: write what the browser read",
      "extra": { "sql": "INSERT INTO stock_takes (item, on_hand) VALUES (?, ?)",
                 "params": ["Dune", "{{on_hand}}"] } },

    { "action": "click", "description": "web: confirm, once the database agrees",
      "element": { "role": "button", "name": "Confirm stock take" },
      "when": { "db_row_exists": {
                  "sql": "SELECT 1 FROM stock_takes WHERE item = ?",
                  "params": ["Dune"] } } }
  ]
}
```

There is no top-level `"domain"`: a run opens a session for each domain its
steps' actions use, and the first step's domain opens first. A step may carry
its own `"domain"` — the flow tools write it so the file reads clearly, and
`validate` fails if it is not the action's own — but the action decides where
it runs.

`{{on_hand}}` is resolved from the run's context, and SQL values are bound as
parameters rather than pasted into the statement. `db_row_exists` is the db
domain's own `when` condition — a run's condition vocabulary is the merge of
every domain it uses.

That workflow ships as `db_web_mixed.json` and runs in CI against a real
browser with **no network and no credentials**: the page is a checked-in
`file://` fixture and the database is a temp file.

### The same domain, a different session

A domain's session is not one fixed thing. The **web** domain launches a
browser by default, or attaches over CDP to an Electron desktop app that is
already running:

```bash
STEPPER_ELECTRON_CDP_PORT=9222 python stepper/main.py run <workflow>
```

Electron renders a DOM, so every web action, every POM and the whole resolver
cascade apply unchanged — only where the `Page` comes from differs. Teardown
does not: a launched browser is closed, an app we merely attached to is
disconnected from and left running.

### What a domain supplies

```
  session     what to open, and how to close it        (required)
  hooks       what runs around each of its steps
  shared      a handle several runs may reuse
  conditions  its own `when` vocabulary, domain-tagged
  preflight   what is missing here, checked before anything opens
```

A domain declares itself from its own folder under `stepper/domains/`
(`web`, `db`, `http`, `mac`, `noop`); the web apps that run on the `web` domain
live beside them under `stepper/sites/`. `register_all_sites` asks
`stepper/bootstrap/discovery.py` for every `domains/*/register.py` and then every
`sites/*/register.py`, so **no central file lists them** and adding one edits
nothing outside its own directory. The `web` domain has no `register.py`: it
registers when `stepper/domains/web/session.py` is imported.

`validate` reports the domains each workflow needs before opening anything:

```
  OK    sd_happy_path     6 steps  [web]
  OK    db_smoke          6 steps  [db]
  OK    db_web_mixed      8 steps  [db, web]
  OK    http_smoke       16 steps  [http]
  OK ?  sd_smoke_test     5 steps  [web]     ← valid, but no browser here
```

`OK ?` means the workflow is well-formed but a domain it needs is not ready on
this machine. `validate` reports that and still exits 0; `run` refuses.

The POM layer stays browser-only. A non-browser domain has no selectors, so it
has no POMs and its actions subclass `ActionStrategy` directly rather than
`GlueAction` — there is nothing to inject a resolver into.

How this came about: [docs/universal-runner-plan.md](docs/universal-runner-plan.md) ·
[docs/mixed-domain-plan.md](docs/mixed-domain-plan.md).

---

## Smart Locators — Resolver Cascade

`ElementResolver` tries strategies in resilience order and stops at the first confident
match, escalating only when cheaper phases are ambiguous:

```mermaid
flowchart TD
    CFG["Locator.to_cfg()"] --> P1["<b>Phase 1 — deterministic</b> · free<br/>role → label → placeholder → text → id → css → xpath"]
    P1 --> Q1{"exactly 1 match?"}
    Q1 -->|yes| ACT["act"]
    Q1 -->|"0 or 2+"| P2["<b>Phase 2 — semantic</b> · local, ~30ms<br/>MiniLM-L6-v2 cosine similarity"]
    P2 --> Q2{"score ≥ 0.80<br/>and unique?"}
    Q2 -->|yes| ACT
    Q2 -->|no| P3["<b>Phase 3 — AI pick</b> · paid<br/>Groq → Gemini → Claude"]
    P3 --> Q3{"confidence ≥ 0.70?"}
    Q3 -->|yes| ACT
    Q3 -->|no| FB["fall back to top semantic result"]

    style P1 fill:#e6f4ea,stroke:#34a853,color:#111
    style P2 fill:#fef7e0,stroke:#fbbc04,color:#111
    style P3 fill:#fce8e6,stroke:#ea4335,color:#111
    style ACT fill:#e8f0fe,stroke:#4285f4,color:#111
```

Priority order mirrors Playwright's own locator guidance: `role` survives redesigns,
`xpath` encodes the whole DOM shape and breaks first. Details and the confidence
constants: [.claude/rules/resolver-cascade.md](.claude/rules/resolver-cascade.md).

Phase 2's model loads on the first semantic comparison, not when the resolver is
built, so a run that never resolves an element (mac, db, noop) never imports
sentence-transformers or torch. That is the difference between ~0.4 s and ~4 s
(warm) or ~25 s (cold) for a one-step non-browser workflow.

The cascade is optional. A POM built with `resolver=None` falls back to its `Locator`'s
CSS candidates and works with no AI, no keys and no network — see
[`examples/plain_pom/`](examples/plain_pom/).

---

## Self-Healing — DOM Snapshot Cascade

When a step fails, `DOMSnapshotCascade` scores every interactive element on the page
before spending a single AI token:

```mermaid
flowchart TD
    E["all ~50 interactive elements"] --> B1["Phase 1 — MiniLM bi-encoder · ~30ms<br/>score every element independently"]
    B1 --> T5["top 5 candidates"]
    T5 --> B2["Phase 2 — cross-encoder re-rank · ~50ms<br/>reads (query | element) as one string"]
    B2 --> D{"score"}
    D -->|"≥ 0.85, unique"| Z["healed cfg ready<br/><b>0 AI tokens</b>"]
    D -->|"≥ 0.85, ambiguous"| A1["~30 tokens"]
    D -->|"0.50 – 0.85"| A2["scoped DOM · ~100 tokens"]
    D -->|"< 0.50"| A3["full ARIA snapshot · ~400 tokens"]

    style Z fill:#e6f4ea,stroke:#34a853,color:#111
    style A3 fill:#fce8e6,stroke:#ea4335,color:#111
```

**The top rung needs no API key.** A unique match above 0.85 is healed from the
element's own attributes — no provider is called, so `--heal` is useful on a stock
install with an empty `.env`. Keys buy the lower rungs, not the feature. Without
them the AI rungs fail per-step and the run reports those heals as failed;
anything the embeddings resolve is still healed for nothing.

Opt a step out with `"heal": false`. Verify a heal landed with `"heal_assert"` —
and note that `heal_assert` is checked on the cached path as well as the cascade,
so a stale `heal_cache.json` entry cannot report a heal it did not achieve.

Apply cached heal suggestions back into the workflow JSON after a run:

```bash
python stepper/main.py heal apply sd_full_heal_flow
```

It finds the most recent `heal_suggestions.json` from a run of *that* workflow under
`reports/`, shows a per-step before/after diff, and patches the JSON in place (`--yes`
to skip confirmation). A suggestion patches only steps with the same description,
action and original element, and the command exits 1 when there is nothing to apply.

`sd_heal_test.json` and `sd_full_heal_flow.json` ship with deliberately broken selectors.
Run them with `--heal 2 --no-heal-cache` to watch the cascade recover each one — no
API key needed. CI does exactly that against the SauceDemo fixtures, with every AI key
unset.

It did not always work. With the cache genuinely off, the healer scored the right
login-form element first for every step but never at the 0.85 that triggered a no-AI
heal (0.73–0.79), so each heal needed an AI pick. A heal now also skips the AI when the
candidate is a *clear winner*: it is the best match on the page and suits the action (a
fill needs a field that takes text; a click a visible, enabled, uncovered control),
scores at least 0.50, and leads the next candidate of any kind by at least 0.25. If the
best match does not suit the action, the AI decides — the runner-up is never promoted.

---

## BrightSky verification

`stepper/brightsky/` verifies workflows stored in a BrightSky backend: it fetches a
version, maps its steps to strict stepper steps, runs them headless through the normal
pipeline, and reports the run back. The backend promotes an unverified version after a
fully passing run (two, with distinct idempotency keys, for a version stepper or Haiku
proposed).

Set two variables, in the environment or in `.env`:

| Variable | What it is |
|---|---|
| `BRIGHTSKY_API_URL` | The backend's base URL, e.g. `http://localhost:3001`. It must be `https`; plain `http` is allowed only for `localhost`, `127.0.0.1` and `::1`, because the token is only sent over https |
| `BRIGHTSKY_BRIDGE_TOKEN` | The bridge token, sent as `Authorization: Bearer <token>`. It is never logged or printed |

```bash
python3 -m stepper brightsky verify openlibrary-find-author   # one workflow's current version
python3 -m stepper brightsky verify --all-unverified          # the whole verification queue
```

Each prints one line per workflow, `<slug> v<N> passed|failed|healed|skipped[: <reason>][ -> proposed v<M>]`.
Add `--show` for a visible browser. `--version N` runs only if N is the current version:
the backend serves no other version's steps, so any other N exits 3.

| Exit | Meaning |
|---|---|
| 0 | every run passed, or the queue was empty (a skipped queue entry leaves the code alone) |
| 1 | a run failed or healed, a report or proposal failed, or the backend failed after one retry |
| 3 | bad input or config: a missing variable, an unsafe URL, a bad slug, a usage error, a 404 on the fetch, or a token rejected (401/403) on any call |

**Healed means failed.** When a step's element cannot be found, the heal cascade runs in a
strict order: one free `embed_direct` try, then two cheap-tier AI tries (the `heal` chain:
Groq, Gemini or Haiku), then one big-model try (`heal_big`, `claude-sonnet-5-5`, which
needs `ANTHROPIC_API_KEY`). A run that needed a heal is still reported `failed`; if every
other step passed, the healed steps are proposed as a new unverified version with source
`stepper` (only `embed_direct` heals) or `haiku` (any AI heal). With no AI key only
`embed_direct` can heal.

**Cost.** `--all-unverified` walks the whole queue, oldest first, with no cap. Each step
that heals or fails can cost two cheap calls and one big-model call, and a version that
keeps failing stays in the queue and is paid for again on every run.

**Schedule.** `.github/workflows/brightsky-verify.yml` runs `--all-unverified` daily and
on `workflow_dispatch`, with the repo secrets `BRIGHTSKY_API_URL` and
`BRIGHTSKY_BRIDGE_TOKEN` (the AI keys are optional). Until both are set it emits a notice
and stays green. GitHub runs it only once the file is on `main`, and disables a public
repo's schedule after 60 days without activity.

---

## Step Controls

| Field | Default | Effect |
|---|---|---|
| `when` | — | Skip the step if the condition is false |
| `retry` | `0` | Retry on failure up to N times |
| `retry_delay_ms` | `1000` | Milliseconds between retries |
| `continue_on_failure` | `false` | `true` → warn and continue; `false` → hard-stop |
| `heal` | `true` | `false` → opt this step out of the healing loop |
| `heal_assert` | — | Post-heal assertion, e.g. `{"url_contains": "/inventory"}` |
| `skip_screenshot` | `false` | Suppress the automatic post-step screenshot |
| `extra` | — | Arbitrary action config; supports `{{var}}` substitution |

Retry, `continue_on_failure` and healing are handled by `StepRunner`, not by the actions
themselves — an action's job is one attempt at one thing.

### `when` conditions

| Condition | Syntax |
|---|---|
| `context_equals` | `{ "key": "k", "value": 0 }` |
| `context_key_exists` | `"key_name"` |
| `context_greater_than` | `{ "key": "gap", "value": 0 }` |
| `context_less_than` | `{ "key": "count", "value": 10 }` |
| `context_between` | `{ "key": "count", "min": 2, "max": 8 }` |
| `url_contains` | `"/account/login"` — web |
| `element_exists` | `"input[name='q']"` — web |
| `db_row_exists` | `{ "sql": "SELECT 1 FROM t WHERE x = ?", "params": [1] }` — db |
| `not` / `all` / `any` | invert / AND / OR |

`when` is always an object. A web or db condition works in a flow that has a
step in that domain; `validate` names a misspelled condition and suggests the
right one, rather than letting a run skip — or run — the step it guards.
`python stepper/main.py book conditions` lists them, generated from the code.

### Flow-level defaults

Declared once at the top; every step inherits unless it overrides. Step always wins:

```json
{
  "continue_on_failure": true,
  "steps": [
    { "action": "ol_ensure_login", "continue_on_failure": false },
    { "action": "screenshot" }
  ]
}
```

### Variables

`variables{}` are substituted at **plan time**, from the workflow's own block. Anything an
earlier step stored is substituted at **runtime**, from the `ExecutionContext` — so
`{{gap}}` resolves to the count a previous step wrote, and `{{item}}` to a value `store`
captured off the page:

```json
{ "action": "ol_collect_books",
  "when":  { "context_greater_than": { "key": "gap", "value": 0 } },
  "extra": { "limit": "{{gap}}" } }
```

A pure `"{{key}}"` reference preserves its type (int, bool); mixed strings like
`"page_{{n}}"` are string-substituted. Runtime substitution reaches `url`, `input_value`,
`element`, `extra`, `when` and `description`, and **fails the step** when the context has
no such name — unlike plan-time substitution, which leaves an unknown token alone. The
difference is where the output goes: a stray token in a log line is a nuisance, one in an
action's arguments is not.

Override any variable without touching the JSON:

```bash
python stepper/main.py run ol_regression_roundtrip \
  --vars '{"query":"Asimov","max_year":1960,"limit":2}'
```

---

## Building a flow from blocks

Every action is a **block** with typed **params**, declared on the class and
generated into everything that describes it — the catalog, a JSON Schema, the
planner's prompt and the book. An agent builds a flow by calling tools, not by
writing JSON from memory:

| Tool | Does |
|---|---|
| `book(chapter)` | Reads the manual. `start-here` gives the five rules; a block, domain or site name gives its chapter |
| `find_blocks(query, domain)` | Which blocks fit — by words, domain or component |
| `make_step(action, description, extra)` | One well-formed step with its `domain` filled in, and its issues |
| `validate_flow(flow)` | Every problem, each with a `path`, a `code`, a `fix` and `did_you_mean` |
| `save_flow(flow, name)` | Validates, writes into the right `workflows/` folder, refuses to overwrite |
| `list_flows(site, domain)` | Every saved flow: valid, ready on this machine (and what is missing), last run |
| `read_flow(name)` | One flow's JSON, its issues and its recent runs — to change an existing flow |
| `run_flow(name, variables, env=…)` | Runs a saved flow in its own process and answers with the run's report |
| `list_runs(flow, status)` | Past runs, newest first, from `reports/` |
| `read_run(run_id)` | One run: failures first, every step, screenshot paths, the end of `run.log` |
| `view_screenshot(run_id, name)` | MCP only: the screenshot itself, as an image |

With the last six an agent closes the loop without a person: build, run, read
why it failed, look at the page, fix, run again.

They live in `stepper/agent_api.py`; `stepper mcp` serves them over MCP
(`pip install -e '.[mcp]'`), and the CLI reaches the same functions:

```bash
python stepper/main.py book start-here
python stepper/main.py blocks add to cart
python stepper/main.py book sd_checkout
echo '{"steps":[{"action":"sd_checkout","description":"pay","extra":{"zip_cod":"1"}}]}' \
  | python stepper/main.py validate --json -
```

`validate` checks what each block declares, not just its name:

| It catches | For example |
|---|---|
| a misspelled, missing or mistyped param | `zip_code` → *did you mean `zip`?*; `expected: [1]` → *give a value of type int* |
| a value the block would refuse at run time | an http `path` without its leading `/`; two SQL statements in one step; `confirm: false` on `mac_run_script` |
| a likely mistake (a warning) | `db_assert_count` on a query with no `COUNT(...)` |
| a selector where it does not belong | an `element` or `css` on a site block |
| a `when` that cannot work | an unknown condition; a db condition in a flow with no db step |
| a `parallel` that would refuse itself | a sub-step that changes state, or acts on another domain |
| a step `domain` that is not the block's | `"domain": "web"` on `db_query` |

Each issue has a `path`, a `code`, a `fix` and often `did_you_mean`; `book errors`
lists the codes. `run` goes through the same checks before it opens a session.

A new action declares its params, and a rule when the type is not enough:

```python
params = (
    Param("zip", "text", aliases=("postal_code",), doc="Postal code"),
    Param("path", "text", required=True, rule=_path_rule,
          rule_doc="start with / and hold no whitespace"),
)
```

`test_action_params_declared.py` checks the declaration against the keys
`_execute` reads.

### How it fits together

```mermaid
flowchart LR
    A["Action classes<br/><i>params · fields · domain</i>"] --> C["catalog"]
    C --> B["book"] & S["JSON Schema"] & P["planner prompt"] & F["find_blocks"]
    A --> K["flowcheck"]
    K --> V["validate_flow · make_step · save_flow"]
    K --> R["PlanValidator → run, validate"]
```

One declaration on the class, everything else generated from it. See
[ARCHITECTURE.md](ARCHITECTURE.md#blocks-params-and-the-flow-tools).

To add this server to an MCP client:

```json
{"command": "python", "args": ["-m", "stepper", "mcp"], "cwd": "<this repository>"}
```

---

## Engine Actions

Registered in `build_default_registry()` and available to every *site* — which
is not the same as every *domain*. All but two act on the **web** domain and
receive a Playwright `Page`; `load_test_data` and `run_workflow` declare no
domain and are handed no session at all.

| Action | Description |
|---|---|
| `navigate` | Go to a URL |
| `click` | Click an element via the resolver cascade |
| `fill` | Type into an input. Nothing else: `extra.press_enter: true` to submit with Enter |
| `hover` | Hover (triggers CSS `:hover` menus) |
| `select` | Choose from a `<select>` by label, index or value |
| `keyboard_press` | Press a key or chord |
| `scroll_to` | Scroll an element into view |
| `wait` | Wait for a selector, URL fragment or fixed seconds |
| `screenshot` | Capture a screenshot to file |
| `store` | Write an arbitrary value into the execution context |
| `store_count` | Count elements via CSS selectors, store in context |
| `assert_count` | Assert element count matches expected |
| `assert_text` | Assert an element's text |
| `assert_visible` | Assert an element is visible |
| `extract_data` | Scrape DOM data into `context.extracted_data` |
| `paginate` | Loop pages, accumulate into `context.paginated_data` |
| `for_each_item` | Loop `context.collected_items`, run sub-steps per item |
| `ensure_login` | Generic login subflow — takes a `login_steps` list |
| `run_workflow` | Run a sub-workflow JSON, then return to the parent flow |
| `parallel` | Run `read_only` sub-steps concurrently in separate tabs |
| `measure_performance` | Collect `first_paint_ms`, `dom_content_loaded_ms`, `load_time_ms` |
| `visual_compare` | Pixel diff against a stored baseline |
| `load_test_data` | Load a JSON test-data file into `context.test_data` |

Site-specific actions (`ol_*`, `sd_*`, `pt_*`) are catalogued in
[.claude/rules/site-actions.md](.claude/rules/site-actions.md).

### Actions from a non-browser domain

Registered by `stepper/domains/db/register.py`, not by the engine — a domain
brings its own actions the same way a site does. `page` here is the
`sqlite3.Connection` the db domain opened:

| Action | Description |
|---|---|
| `db_execute` | Run a statement that changes the database, and commit it |
| `db_query` | Read the first column of the first row into the context |
| `db_assert_count` | Count rows and compare against `extra.expected` |

SQL values come from `extra.params` and are **bound, never interpolated** — a
`{{name}}` inside a param reads a value an earlier step stored, and an
unresolved one fails the step rather than being written as a literal.

The db domain also registers one `when` condition, `db_row_exists`. Full tables
for every site and domain: [.claude/rules/site-actions.md](.claude/rules/site-actions.md).

The **http** domain (`stepper/domains/http/`) checks an app through its API, with
nothing but the standard library. `page` is a client that sends to
`STEPPER_HTTP_BASE_URL` and keeps the last answer for the checks:

| Action | Description |
|---|---|
| `http_request` | Send one request (`method`, `path`, optional `json` and `headers`); any status is an answer |
| `http_assert_status` | The last answer's status equals `extra.expected` |
| `http_assert_json` | A dotted `path` in the last JSON body `equals`, `contains`, has `length`, or `exists` |
| `http_store` | Copy a value from the last JSON body into the context as `store_as` |

A `json` body is sent as the request body, never pasted into the URL, and an
unresolved `{{name}}` in `path` or `json` fails the step. The checks fail on the
absent fact: no request yet, a body that is not JSON, a path that is not there.
A workflow can mix it with `web`: create a record through the UI, then check it
through the API in the same run.

The **mac** domain (`stepper/domains/mac/`) drives the logged-in user's Mac. `page`
is a handle whose methods run AppleScript, CoreGraphics mouse events and
Accessibility lookups in subprocesses:

| Action | Description |
|---|---|
| `mac_run_script` | Run AppleScript; refuses without `extra.confirm: true` |
| `mac_click` | Real mouse click at screen points, at an offset in an app's window (`relative: "window"`), or on an element found by its label (`element: "Learn more"`) |
| `mac_drag` | Press, drag, release; screen or window-relative |
| `mac_keypress` | One key with optional modifiers: `"cmd+t"`, `"pagedown"` |
| `mac_type` | Type text into the front app |
| `mac_screenshot` | All displays to a PNG |

Every mac action except the screenshot takes `extra.expect`
(`window_title_contains`, `front_app`, `element`), so a step passes only once
its effect is visible. Aiming, keys, permissions and how Chrome's page tree is
reached: [docs/mac-domain.md](docs/mac-domain.md).

---

## Workflows

Thirty-one ready-to-run workflows — `python stepper/main.py list` prints this table
live from disk, and `python stepper/main.py validate` adds the domains each one
opens. The ones marked **hermetic** need no network and no credentials. Run any of them from the repo root:

```bash
python stepper/main.py run <workflow-name>
```

**OpenLibrary** — `stepper/sites/openlibrary/workflows/`

| Workflow | What it showcases |
|---|---|
| `ol_search_and_add.json` | Main flow: clear → search → add → assert |
| `ol_add_only.json` | Idempotent append — no clear step |
| `ol_ensure_count.json` | Top-up to target N via `when` + `{{gap}}` |
| `ol_regression_roundtrip.json` | Full lifecycle + delta and absolute asserts |
| `ol_multi_author.json` | Two-query sequential composition |
| `ol_parallel_perf.json` | Three pages benchmarked concurrently |
| `ol_smoke_test.json` | `when`-guarded + `continue_on_failure` soft-fail |
| `ol_idempotency_test.json` | Add the same books twice → count must not grow |
| `ol_data_driven.json` | Data-driven runs via `--data testdata.json` |
| `login.json` | Reusable login subflow |

**SauceDemo** — `stepper/sites/saucedemo/workflows/`

| Workflow | What it showcases |
|---|---|
| `sd_happy_path.json` | Login → add to cart → checkout |
| `sd_multi_product.json` | Add multiple products, verify cart |
| `sd_smoke_test.json` | Smoke check with `continue_on_failure` |
| `sd_heal_test.json` | Self-healing under a changed selector |
| `sd_full_heal_flow.json` | Full heal demo — broken selectors throughout |

**phpTravels** — `stepper/sites/phptravels/workflows/` · *hermetic against fixtures*

| Workflow | What it showcases |
|---|---|
| `hotel_booking.json` | Login → typeahead search → select → book, with a confirmation read back |

**the-internet** — `stepper/sites/ti/workflows/` · *hermetic against fixtures*

The interactions the other sites do not exercise. Generated from a crawl by
`/discover-site` + `/generate-poms`, then run — which is how two real bugs in them
surfaced.

| Workflow | What it showcases |
|---|---|
| `log_in_and_view_the_secure_area.json` | Form POST, session cookie, redirect, flash message |
| `log_out_from_secure_area.json` | The same in reverse, confirming the flash |
| `check_and_uncheck_checkboxes.json` | Inputs whose label text is a sibling node, not a `<label>` |
| `select_an_option_from_the_dropdown.json` | A native `<select>`, driven by `select_option` rather than the cascade |
| `trigger_and_dismiss_javascript_alerts.json` | All three native dialogs — alert, confirm, prompt |
| `hover_over_elements_to_reveal_hidden_text.json` | A link that is in the DOM but unclickable until hovered |
| `open_a_new_window_and_switch_to_it.json` | `target="_blank"` and switching to the new page |
| `drag_and_drop_columns.json` | HTML5 drag-and-drop, with an observable result |

**Pathly Studio** — `stepper/sites/pathly/workflows/` · *needs the app running*

An Electron app, reached over CDP. Still the `web` domain — same actions, same POMs,
same cascade; only where the `Page` comes from differs. Nothing here launches the app.

**`STEPPER_ELECTRON_CDP_PORT` is what arms that refusal.** With it set and
nothing listening, `run` stops at plan time in about a fifth of a second. With it
*unset* there is nothing to check, so preflight only looks for an installed browser:
the run launches an ordinary Chromium, and the first Pathly step fails against a page
that was never Pathly. Measured both ways:

```
STEPPER_ELECTRON_CDP_PORT=9222, nothing listening
  error: web: nothing is listening on CDP port 9222 … start it with --remote-debugging-port=9222

unset
  ▶ Step 1: Navigate to settings panel
  ✗ pathly_navigate_panel: the element did not resolve on the attached page
  Result: 0/1 passed
```

The second is still a clear failure rather than a false pass — that is what the
propagation rules buy — but it costs a browser launch and names the selector rather
than the missing variable.

| Workflow | What it showcases |
|---|---|
| `pathly_smoke.json` | Attach, open a project, walk the main panels |
| `pathly_settings.json` | Read the routing engine into the context — read-only |
| `pathly_wizard_smoke.json` | The flow wizard end to end |

**db** — `stepper/domains/db/workflows/` · *hermetic, no browser required*

| Workflow | What it showcases |
|---|---|
| `db_smoke.json` | SQLite only — seed, read back, assert, gate a step on `db_row_exists` |
| `db_web_mixed.json` | **A browser session and a database connection in one run**, sharing a context and a report. Hermetic: a `file://` fixture page and a temp database |

**http** — `stepper/domains/http/workflows/` · *hermetic with its fixture, no browser required*

| Workflow | What it showcases |
|---|---|
| `http_smoke.json` | An API from create to gone — store an id, reuse it in a path, check status and JSON fields. Runs against `stepper/domains/http/fixtures/server.py`, a stdlib todo API on loopback, or any app with the same routes |

**noop** — `stepper/domains/noop/workflows/` · *hermetic, not a real site*

| Workflow | What it showcases |
|---|---|
| `noop_smoke.json` | The engine running with no browser, no resolver and no POMs — its test asserts Playwright never reaches `sys.modules` |

The two below need an argument, since one takes a path and the other a database:

```bash
python stepper/main.py run db_smoke

python stepper/main.py run db_web_mixed \
  --vars "{\"page_url\": \"file://$PWD/stepper/domains/db/fixtures/inventory.html\"}"
```

---

## Examples

[`examples/plain_pom/`](examples/plain_pom/) drives the same OpenLibrary page objects
directly from pytest — no engine, no resolver, no AI. It is the counterpart to
`ol_search_and_add.json`: the same flow written imperatively.

```bash
cd examples/plain_pom && pytest tests/ -v
```

It exists to keep the POM layer honest. POMs there are constructed without `page=` or
`resolver=`, so if anything in the POM layer ever starts depending on the engine, this
suite breaks first.

The trade-off it demonstrates:

| Capability | Plain POM | Stepper workflow |
|---|---|---|
| Data-driven cases | `testdata.json` + `pytest_generate_tests` | `variables{}` in JSON |
| State between steps | a Python dict passed around | `{{gap}}` resolved at runtime |
| Conditional execution | `if` in the test body | declarative `when:` guard |
| Retry | manual `try/except` | `retry` / `retry_delay_ms` per step |
| Composition | copy-paste or a helper | `run_workflow` action |
| Parallelism | asyncio boilerplate in the test | `parallel` action |
| Screenshots / reports | manual calls | observer fires after every step |
| Broken selector | test fails | resolver cascade, then healer |

---

## A green step means it happened

The most useful property this framework has is not the resolver or the healer. It is
that a step which did not do its job says so.

That is harder than it sounds, because an interaction reports a miss in three
different ways depending on which path it took — and an action author needs to know
which one they are writing against:

| Path | Where | A missed interaction shows up as |
|---|---|---|
| `_interact()` | page objects, one named element | **`False`** — for the interaction itself, never an exception |
| handle + index | page objects, picking out of a collection | `False` if the collection is empty — then **`False` or an exception**, depending on the method |
| resolve + locator | the engine's own `click` / `fill` / `hover` | **`failed`** if nothing resolved or confidence is below the gate; an **exception** if the interaction fails |

The first is the one that bites. A missing selector, a resolver confidence below
threshold, and a click that did not land all come back the same way, as `False`. Drop
that value and the step reports `passed` for something that never happened. Where the
other two rows raise, they are safe by comparison: `StepRunner`'s retry loop catches
an exception into a failed step.

One qualification on that first row. `_interact` wraps the *interaction* in a `try`,
but the `resolver.resolve()` call sits outside it — so the cascade itself isolates its
deterministic strategies. One whose `collect()` raises is logged at `ERROR` and skipped,
and the others still run. If none of them finds the element, the result is not-found
with `method="strategy-error:<name>"`, and the fuzzy fallbacks are **not** consulted:
a broken strategy must not be papered over by a keyword match on the description.
`stepper/tests/unit/test_strategy_isolation.py` holds both halves.

The second path exists because the cascade resolves exactly one element, so picking
the first of several rows or following a pagination link has to go to the driver
directly — 16 call sites in 14 methods across 8 page objects. It carries its own rule
in [.claude/rules/pom-layer.md](.claude/rules/pom-layer.md), because it also loses the
hover that `_interact` does for free.

Its second column is genuinely two answers, which is why the row says so. **7 of those
16 calls sit inside a `try` and come back as `False`; the other 9 raise.** The clearest
case is a pair of adjacent methods in one file:

```python
# saucedemo/inventory_page.py
async def add_to_cart_by_name(...):        # click inside try → except → return False
async def remove_from_cart_by_name(...):   # bare click      → raises
```

So a caller cannot infer the contract from the fact that it is a handle path — **read
the method**. Both outcomes are handled correctly downstream, which makes this an
inconsistency rather than a defect: the `False` is caught by the propagation rule
above, the exception by `StepRunner`. Worth making uniform, and not in a documentation
pass.

The third path had gaps of its own; they are [closed below](#the-four-gaps-that-were-open-and-are-not-now).

Every site in this tree once dropped that `False` on the floor, and it hid real
defects:

| It reported | What was actually true |
|---|---|
| `10/10 passed` | Nine interactions against an app whose wizard never opened |
| `1/1 passed` | A CSS selector matching **zero** elements |
| `2/2 passed` | A login flow run with the **wrong password** |
| `8/8 passed` | A workflow writing the literal `{{item}}`, asserted against the same unresolved string |

None was found by reading. `validate` reported every workflow sound throughout. They
surfaced the first time something ran the flows against a real page.

So ten rules now fail the build. The first four are static — which matters, because
they reach the sites this environment cannot execute; the rest run the action and read
its status:

| Rule | Where |
|---|---|
| No page object discards `_interact`'s result | `tests/unit/test_failure_propagation.py` |
| No action drops a page object's reported flag | same — `_ = await …` is the documented opt-out |
| Every page object accepts **and stores** `behaviour` | `tests/unit/test_pom_behaviour_optional.py` |
| No element-handle click without a `_hover` before it | same |
| An assertion with nothing to assert fails | `tests/unit/test_assertion_input_validation.py` |
| A booking with no confirmation fails | `tests/unit/test_phptravels_failure_propagation.py` |
| A not-found element fails the step, and never skips it | `tests/unit/test_not_found_fails_the_step.py` |
| A click below the confidence gate fails rather than warns | same |
| A loop reports the failures of the sub-steps it ran | `tests/unit/test_for_each_item_action.py` |
| A typo'd action inside a dispatcher fails validation | `tests/unit/test_plan_validator.py` |

Each was checked by reverting the fix it guards and confirming it fails. A rule that
has never failed is a rule nobody has tested.

The same principle applies to the reporting actions, where the hole needs no broken
page to open — one misspelled key is enough. `assert_text` defaulted its expected
value to `""`, which `contains` finds inside every string there is; `assert_count`
defaulted *both* sides of its comparison to `0`. Either step could report on a page
it had never looked at. Both now fail as configuration errors, while an explicit `""`
or `0` remains a real expectation the page can contradict.

A step whose job is to read a fact fails when the fact is absent, too:
`pt_book_hotel` filled the form, clicked the button, found neither a confirmation
banner nor a booking reference, and reported passed with a `logger.warning` as the
only trace.

### The four gaps that were open, and are not now

Review of the documentation pull request turned these over — three by reading the
claims against the code, the fourth found while verifying the fix for the other
three. Each is the same defect as the ones above: a step that did not do its job,
reported as though it had. They are closed, with the measurement that found each one
and the measurement that closed it.

**`for_each_item` reported `passed` whatever its sub-steps did.** It caught every
per-item exception, logged it, took an error screenshot, and discarded the results
list `_run_sub_steps` returns. Two items whose sub-step could not even be constructed:

```
                        before          after
items iterated          2               2
every sub-step          raised          raised
step status             'passed'        'failed'
step error              ''              3 sub-step failure(s) across 3 item(s): …
```

It took a screenshot *of the error* and then reported the step passed.
`stop_on_failure` stays `False` — a bad item must not abandon the rest of the
collection — because continuing past a failure is not the same as reporting it
passed. That distinction is the whole fix.

**`validate` did not look inside dispatchers.** `PlanValidator` recursed through
`extra` for `when` clauses but not for action names, so a typo'd action inside
`for_each_item` passed `validate` and failed only at run time, after a session had
opened:

```
                        before                  after
top-level typo          1 validation error      1 validation error
nested in extra.steps   PASSED (not caught)     unknown action '…' in a sub-step
```

Fixing it immediately found that the test covering this had been building a registry
`main` never validates against — it omitted the subflow action, and `ol_data_driven`
calls `run_workflow` from inside a `for_each_item` body. Nothing had ever looked
there.

**The engine's page primitives returned `skipped` for a not-found element** — seven
call sites across `click`, `fill`, `hover`, `select`, `scroll_to` and
`keyboard_press`. `skipped` is what a false `when:` clause produces for a step
deliberately not run, so a report could not tell "we chose not to" from "we tried and
could not", and neither could anything downstream: `success_rate` is
`passed / (passed + failed)` and the CLI exits on `any(status == "failed")`. Clicking
a selector that matched nothing, on a real page:

```
before  {"passed": 1, "failed": 0, "skipped": 1, "success_rate": 1.0}   exit=0
after   {"passed": 1, "failed": 1, "skipped": 0, "success_rate": 0.5}   exit=1
```

`skipped` now means one thing: a step deliberately not run. Every remaining skip in a
shipped run carries a `when:` clause as its reason.

**And one found by verifying that fix.** Healing a deliberately broken selector
against a real page, the resolver located the button at 45% confidence — below the
`CONFIDENCE_WARN` gate — so `click` returned `warned` and did not click. No counter
reads `warned`:

```
before  {"total_steps": 3, "passed": 2, "failed": 0, "skipped": 0, "success_rate": 1.0}   exit=0
after   {"total_steps": 3, "passed": 2, "failed": 1, "skipped": 0, "success_rate": 0.67}  exit=1
```

Three steps, one of which never happened, and `passed + failed + skipped = 2`. Worse
than the skip it sat beside — at least a skip was counted. And because the heal loop
fires on failed-or-skipped, a step the healer exists to rescue was dropped instead of
healed. It heals now: the same run shows `⚕ Healing step 3 (attempt 1/2)` where before
it showed nothing.

Each fix was checked by reverting it and confirming its tests fail — 8, 3, 3 and 3
respectively — and the whole hermetic set was re-run after: all eight the-internet
flows, `hotel_booking`, `db_web_mixed`, `db_smoke` and `noop_smoke`, unchanged.

---

## Running without a network

Three of the demo sites are public applications this repo does not control, and one is
a desktop app. That makes them a bad first impression and a worse CI dependency. So the
flows that can be made hermetic, are. Twelve need nothing beyond this repo and the
command that starts them — no account, no key, no host. Each line below is the whole
setup; `hotel_booking` also wants an email and password, which its own site refuses to
default, and the two here are the fixture server's rather than anyone's account:

```bash
# the-internet — eight flows
python stepper/sites/ti/fixtures/server.py --port 8099 &
TI_BASE_URL=http://127.0.0.1:8099 python stepper/main.py run <workflow>

# phpTravels — the booking flow
python stepper/sites/phptravels/fixtures/server.py --port 8098 &
PHPTRAVELS_BASE_URL=http://127.0.0.1:8098 \
PHPTRAVELS_EMAIL=user@phptravels.com PHPTRAVELS_PASSWORD=demouser \
    python stepper/main.py run hotel_booking

# db — one with a browser, one without
python stepper/main.py run db_smoke
python stepper/main.py run db_web_mixed \
  --vars "{\"page_url\": \"file://$PWD/stepper/domains/db/fixtures/inventory.html\"}"

# http — an API, no browser
python stepper/domains/http/fixtures/server.py --port 8096 &
STEPPER_HTTP_BASE_URL=http://127.0.0.1:8096 python stepper/main.py run http_smoke
```

Each site is pointed elsewhere through the base-URL environment variable it already
had, so **no production code changes** to run against a fixture. `127.0.0.1` bypasses
any egress proxy, and the servers are `http.server` from the standard library.

The fixtures reproduce what the page objects actually select on — a typeahead that
offers several matches, tabs that give two buttons the same accessible name, checkbox
labels that are sibling text nodes rather than `<label>` elements, a form POST with a
session cookie and two redirects.

**What they are not:** reconstructions, not captures. A passing flow proves the
selector matches *that* markup and that the engine path behind it works end to end. It
does not prove the selector still matches the live site. Each fixture directory's
`README.md` says so, and says what to do when the real host becomes reachable — run the
same workflow with the base-URL variable unset, and treat any disagreement as fixture
drift.

---

## Testing

```bash
# Unit — no browser, no network, no credentials. ~2,470 tests, under a minute.
pytest stepper/tests/unit/

# Stepper integration — real browser
pytest stepper/tests/ --ignore=stepper/tests/unit

# Plain-POM example — real browser + OpenLibrary credentials
cd examples/plain_pom && pytest tests/
```

The unit suite is browser-free as a *contract*, not a convenience. Two tests run in
subprocesses and assert that a non-browser workflow never puts Playwright into
`sys.modules`, and the suite passes unchanged with Playwright uninstalled (14 tests skip),
with no browsers installed, and with no `PLAYWRIGHT_BROWSERS_PATH` set. Tests that need to
know about a browser build own their own browsers directory rather than reading the
machine's.

CI runs the unit suite as a fast gate, then smoke workflows and integration tests against
a real browser. The mixed web+db workflow runs there too, with no network and no
credentials. See [.github/workflows/ci.yml](.github/workflows/ci.yml).

---

## Reports & Artifacts

| Artifact | Location | Generated by |
|---|---|---|
| Allure report | `reports/allure-results/` | `AllureReporter` |
| JSON report | `report.json` | `JsonReporter` |
| Test run folder | `reports/<timestamp>_<name>/` | `RunReportReporter` |
| Step results | `reports/<run>/results.json` | includes `heal_attempts` on healed steps |
| Heal suggestions | `reports/<run>/heal_suggestions.json` | `StepRunner` |
| Screenshots | `reports/<run>/screenshots/` | auto after each step |
| Run log | `reports/<run>/logs/run.log` | file log handler |
| Performance data | `artifacts/performance.json` | `measure_performance` |

```bash
allure serve reports/allure-results
```

---

## Design Principles

| Principle | Implementation |
|---|---|
| **SRP** | `StepRunner` runs steps, `ElementResolver` finds elements, `BookSearchPage` knows one page |
| **OCP** | New site or domain = new folder + `register.py`. New action = subclass + register. No edits to existing code |
| **DIP** | `StepRunner` depends on the `ActionFactory` interface, never on a concrete action |
| **POM** | Every selector lives in a `Locators` inner class — never duplicated in JSON or glue |
| **Data-driven** | Logic is JSON, parameters are variables, env overrides config |

Patterns used and where: [.claude/rules/design-patterns.md](.claude/rules/design-patterns.md).

---

## Documentation

| Topic | Where |
|---|---|
| **Where things stand, and what is known to be wrong** | **[docs/state-of-the-stepper.md](docs/state-of-the-stepper.md)** |
| **Pointing Stepper at your own app** | **[docs/adding-your-app.md](docs/adding-your-app.md)** |
| The local web UI: install, start, security, launcher | [docs/ui.md](docs/ui.md) |
| Architecture diagrams and data flow | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Engine responsibility map | [stepper/engine/ARCHITECTURE.md](stepper/engine/ARCHITECTURE.md) |
| Working in this repo (for Claude Code) | [CLAUDE.md](CLAUDE.md) |
| POM layer rules | [.claude/rules/pom-layer.md](.claude/rules/pom-layer.md) |
| Glue layer rules | [.claude/rules/glue-layer.md](.claude/rules/glue-layer.md) |
| Three-layer contract | [.claude/rules/three-layer-contract.md](.claude/rules/three-layer-contract.md) |
| Resolver cascade | [.claude/rules/resolver-cascade.md](.claude/rules/resolver-cascade.md) |
| Site action reference | [.claude/rules/site-actions.md](.claude/rules/site-actions.md) |
| Design patterns | [.claude/rules/design-patterns.md](.claude/rules/design-patterns.md) |
| Playwright pitfalls the POMs guard against | [docs/playwright-pitfalls.md](docs/playwright-pitfalls.md) |
| How the engine stopped depending on the browser | [docs/universal-runner-plan.md](docs/universal-runner-plan.md) |
| Why the framework is shaped this way — the original design narrative | [docs/exam-submission.md](docs/exam-submission.md) |
| How one run came to hold several domains | [docs/mixed-domain-plan.md](docs/mixed-domain-plan.md) |
| The mac domain: actions, aiming, `expect`, permissions | [docs/mac-domain.md](docs/mac-domain.md) |

---

## License

See [LICENSE](LICENSE).
