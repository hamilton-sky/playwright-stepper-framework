# Stepper Framework — Architecture

How a JSON step becomes a browser action, and what happens when it fails.

- [The three layers](#the-three-layers)
- [Repository map](#repository-map)
- [Blocks, params and the flow tools](#blocks-params-and-the-flow-tools)
- [Running a workflow, end to end](#running-a-workflow-end-to-end)
- [One step's lifecycle](#one-steps-lifecycle)
- [Action execution — the template method](#action-execution--the-template-method)
- [Element resolution cascade](#element-resolution-cascade)
- [Self-healing cascade](#self-healing-cascade)
- [BrightSky verification](#brightsky-verification)
- [Configuration](#configuration)
- [Reporting](#reporting)
- [Extension points](#extension-points)

---

## The three layers

The central constraint: **a CSS selector may exist in exactly one place — a `Locator`
inside a POM.** Neither the JSON above nor the engine beside it may name an element.

```mermaid
flowchart TD
    F["<b>Flow</b> — stepper/sites/*/workflows/*.json<br/><i>order, conditions, variables</i><br/>no selectors, no imperative logic"]
    G["<b>Glue</b> — stepper/sites/*/pages/*.py<br/><i>one action, one job</i><br/>injects page, resolver, behaviour"]
    P["<b>POM</b> — poms/*/pages/*.py<br/><i>selectors + raw page interactions</i><br/>no flow logic, no credentials"]
    B["Playwright → Browser"]

    F -->|action name + params| G
    G -->|method calls| P
    P -->|driver / resolver| B

    style F fill:#e8f0fe,stroke:#4285f4,color:#111
    style G fill:#e6f4ea,stroke:#34a853,color:#111
    style P fill:#fef7e0,stroke:#fbbc04,color:#111
    style B fill:#f1f3f4,stroke:#9aa0a6,color:#111
```

**Dependency direction is one-way: Flow → Glue → POM.** `poms/` imports nothing from
`stepper/`, which is what lets the POM layer run with no engine at all — see
[`examples/plain_pom/`](examples/plain_pom/).

Rules: [three-layer-contract.md](.claude/rules/three-layer-contract.md) ·
[pom-layer.md](.claude/rules/pom-layer.md) ·
[glue-layer.md](.claude/rules/glue-layer.md)

---

## The fourth axis — domains

The three layers say **where code lives**. A domain says **what a step acts on**.

Everything above describes the browser path, which is most of the tree. It is not the
only path. `StepRunner` holds no page: it holds a `SessionSet`, and per step it asks the
action which domain it belongs to and looks that domain's session up.

```mermaid
flowchart TD
    R["<b>StepRunner</b><br/>steps, results, retry, healing, observers<br/><i>knows nothing about browsers or selectors</i>"]
    S["<b>SessionSet</b><br/>lazy open · reverse-order close"]
    W["<b>web</b><br/>Playwright Page"]
    D["<b>db</b><br/>sqlite3 Connection"]
    H["<b>http</b><br/>HttpClient"]
    M["<b>mac</b><br/>MacHandle"]
    N["<b>noop</b><br/>a bare object"]

    R -->|"which domain is this action?"| S
    S --> W
    S --> D
    S --> H
    S --> M
    S --> N

    style R fill:#e6f4ea,stroke:#34a853,color:#111
    style S fill:#e8f0fe,stroke:#4285f4,color:#111
    style W fill:#fef7e0,stroke:#fbbc04,color:#111
    style D fill:#fef7e0,stroke:#fbbc04,color:#111
    style H fill:#fef7e0,stroke:#fbbc04,color:#111
    style M fill:#fef7e0,stroke:#fbbc04,color:#111
    style N fill:#f1f3f4,stroke:#9aa0a6,color:#111
```

A domain supplies five things. Only `session` is required:

```
  session     (cfg, settings, reporter, *, shared) -> SessionAdapter
  hooks       (screenshots_dir) -> list[StepHook]        what runs around its steps
  shared      (cfg, settings) -> async ctx manager       reused across runs
  conditions  () -> ConditionRegistry                    its own `when` vocabulary
  preflight   (cfg, settings) -> list[str]               what is missing here
```

Four things that used to be global are now per-domain — the session, the hooks, the
`when` vocabulary, the preflight. One thing deliberately is **not**: the
`ExecutionContext` is shared by every step of every domain. That is how a value a
browser step scraped reaches a database step in the same run.

A domain declares itself from its own folder under `stepper/domains/`. Web apps
are not domains: they are *sites* on the `web` domain and live under
`stepper/sites/`. `register_all_sites` finds every `domains/*/register.py`, then
every `sites/*/register.py`, through `bootstrap/discovery.py`, so **no central
file lists the domains** and adding one edits nothing outside its own directory.
(`web` is the exception with no `register.py`: importing
`stepper/domains/web/session.py`, which `bootstrap/pipeline.py` does, registers it.)

```python
# stepper/domains/db/register.py
DB_DOMAIN = Domain(name="db", session=SqliteSession, hooks=no_hooks,
                   shared=no_shared, conditions=db_conditions, preflight=db_preflight)

def register(registry, screenshots_dir=None) -> None:
    DbActions.register(registry)
    register_domain(DB_DOMAIN)
```

**Plan time knows the domains before anything opens.** `validate` walks a workflow —
sub-steps included — maps each action to its domain, and prints the result; `run`
additionally asks each domain's preflight what is missing and refuses before a browser
launches or a connection opens.

```
  OK    sd_happy_path     6 steps  [web]
  OK    db_web_mixed      8 steps  [db, web]
  OK ?  sd_smoke_test     5 steps  [web]     ← valid, but no browser on this machine
```

**The POM layer stays browser-only.** A non-browser domain has no selectors, so it has
no POMs, and its actions subclass `ActionStrategy` directly rather than `GlueAction` —
`GlueAction` exists to enforce resolver injection into POMs, and there is nothing to
inject into. The three-layer contract above is unchanged for every site — every web app
under `stepper/sites/`.

How this came about, ticket by ticket, with what deviated from the plan:
[docs/universal-runner-plan.md](docs/universal-runner-plan.md) ·
[docs/mixed-domain-plan.md](docs/mixed-domain-plan.md).
Where things stand now: [docs/state-of-the-stepper.md](docs/state-of-the-stepper.md).

---

## Repository map

```
poms/                          POM layer — no dependency on stepper/
├── shared/
│   ├── base_page.py           BasePage — _interact() dispatches resolver vs driver
│   ├── locator.py             Locator value object — to_cfg() / css_candidates()
│   ├── driver.py              PlaywrightDriver — the Adapter over Playwright's Page
│   ├── interfaces.py          IBrowserDriver, IElementHandle
│   ├── constants.py           CONFIDENCE_AUTO / CONFIDENCE_WARN
│   └── performance.py         Navigation-timing capture
│   ├── config.py              load_config_data() — the loader every site's config uses
│   ├── diagnostics.py         log_swallowed() — swallowed exceptions, visible on demand
├── openlibrary/ saucedemo/ phptravels/ ti/ pathly/
│   ├── config.py              load_settings() — YAML + env (pathly has none)
│   ├── data/testdata.json     Data-driven cases (where a site has them)
│   └── pages/                 One class per page; selectors live here and nowhere else

stepper/
├── main.py                    Entry point; the pipeline is in bootstrap/pipeline.py:
│                              RunConfig, prepare_run (plan + validate + preflight,
│                              no browser), build_pipeline, execute
├── cli.py · __main__.py       Subcommands: list, actions, run, validate (--json),
│                              book, blocks, schema, mcp, brightsky
├── agent_api.py               book, find_blocks, make_step, validate_flow, save_flow,
│                              list_flows, read_flow, run_flow, list_runs, read_run
├── mcp_server.py              The same over MCP (stdio), plus view_screenshot
├── book/                      The Stepper book: chapters/*.md (start-here, rules,
│                              errors), recipes/*.json; every other chapter generated
├── bootstrap/                 discovery, settings, infra (registration, resolver),
│                              reporter wiring, pipeline (the run pipeline)
├── engine/                    Imports no domain and no site
│   ├── interfaces.py          ActionStrategy, ResolverStrategy, ReporterStrategy,
│   │                          StepConfig, StepResult, ExecutionContext
│   ├── domain.py              Domain contract + registry
│   ├── session.py             SessionAdapter, NullSession, SessionSet
│   ├── transport.py           Shared HTTP transport (http domain, BrightSky)
│   ├── params.py              Param + the datatypes: what each action reads from extra
│   ├── catalog.py             Blocks, conditions, JSON Schema, planner prompt — from
│   │                          the registry, never hand-written
│   ├── flowcheck.py           Param / field / domain / when / parallel checks on raw
│   │                          step dicts, as structured issues
│   ├── actions/               The 23 engine actions, grouped by what they do
│   │   ├── factory.py         ActionRegistry + build_default_registry()
│   │   ├── basic.py           navigate, click, fill, hover, select, wait,
│   │   │                      scroll_to, keyboard_press, screenshot
│   │   ├── assertions.py      assert_count/text/visible + store_count, store
│   │   ├── data.py            extract_data, load_test_data
│   │   ├── flow.py            for_each_item, ensure_login, paginate, parallel
│   │   │                      — the ones that dispatch sub-steps
│   │   ├── subflow.py         run_workflow — runs another workflow file
│   │   ├── measurement.py     measure_performance, visual_compare
│   │   ├── _common.py         helpers shared across the above
│   │   ├── strategies.py      Re-export shim over all of them (import path kept)
│   │   └── sub_step_mixin.py  Nested-step dispatch for for_each_item / ensure_login
│   ├── resolvers/             The cascade — strategies.py, element_resolver.py,
│   │                          ai_pick_resolver.py, shadow_runner.py
│   ├── healer/                dom_snapshot.py, ai_healer.py, heal_cache.py,
│   │                          visual_bridge.py, annotator.py
│   ├── runner/                step_runner.py, hooks.py (StepHook), when_eval.py
│   ├── planner/               JSON + AI planners, schema extraction, validation
│   ├── reporter/              Console, JSON, Allure, Composite
│   ├── glue/                  PageModule ABC + GlueAction base
│   ├── ai/                    Provider chain (Groq → Gemini → Claude)
│   └── browser/               human_behaviour.py (part of the action contract)
├── domains/<domain>/          Kinds of session: web, db, http, mac, noop
│   │                          register.py, session.py, actions.py, workflows/
│   │                          (web: session.py, launch.py, hooks.py, conditions.py,
│   │                          anti_detection.py — its actions are the engine's)
├── sites/<site>/              Apps on the web domain: openlibrary, saucedemo,
│   │                          phptravels, ti, pathly
│   ├── pages/                 Glue — wraps POMs into named actions
│   ├── workflows/*.json       Declarative flows
│   ├── fixtures/              Local stand-in served on loopback (where present)
│   └── register.py            Wires the site's PageModules into the registry
├── brightsky/                 BrightSky verification adapter
└── tests/unit/                Fast, mocked, no browser

The pre-#48 import paths — `stepper.sites.{db,http,mac,_noop}`,
`stepper.bootstrap.session`, `stepper.engine.pages`,
`stepper.engine.browser.{anti_detection,conditions}` — were kept for one
release as aliases and are now removed. Use the paths above.

examples/plain_pom/            POMs driven with no engine and no resolver
docs/playwright-pitfalls.md    Failure modes the POM layer guards against
```

---

## Blocks, params and the flow tools

Every action is a **block**. It declares what it reads, on the class — `params`
(the `extra` keys, each a `Param` with a type, required/default, enum, aliases,
a `one_of` group and an optional value rule), `fields` (the top-level step
fields it reads, such as `element`), `domain`, `read_only`, `sub_step_keys` and
an `example`. Everything that describes a block is generated from those
declarations, so none of it can drift from the code:

```mermaid
flowchart LR
    D["Action classes<br/><i>params · fields · domain · example</i>"] --> R["ActionRegistry<br/>+ ConditionRegistry per domain"]
    R --> C["catalog.py<br/>blocks · conditions · types"]
    C --> B["book/<br/>generated chapters"]
    C --> S["JSON Schema"]
    C --> P["planner prompt"]
    C --> F["find_blocks"]
    R --> K["flowcheck.py<br/>structured issues"]
    K --> V["validate_flow · make_step<br/>save_flow · validate --json"]
    K --> PV["PlanValidator<br/>run · validate"]

    style D fill:#e8f0fe,stroke:#4285f4,color:#111
    style C fill:#e6f4ea,stroke:#34a853,color:#111
    style K fill:#fce8e6,stroke:#ea4335,color:#111
```

| Module | Holds |
|---|---|
| `engine/params.py` | `Param`, the 19 datatypes, `STEP_FIELDS`, `SELECTOR_KEYS` |
| `engine/catalog.py` | `build_catalog()` — blocks, domains, types, conditions; `json_schema()`; `prompt_block()` |
| `engine/flowcheck.py` | `check_flow()` / `step_issues()` — each problem an `Issue(path, code, message, severity, fix, did_you_mean, see)` |
| `engine/planner/validator.py` | `PlanValidator` — the gate `run` and `validate` pass through; it reuses `step_issues` and `sub_step_problem` |
| `agent_api.py` | The tools an agent builds a flow with, and runs it and reads its report with |
| `mcp_server.py` | Those over MCP, plus `view_screenshot`; `python -m stepper mcp` |
| `book/` | `book(chapter)` — hand-written rules plus generated block, domain, site, type and condition chapters |

What `validate` reports, beyond an unknown action or a missing description:

| Check | Example it catches |
|---|---|
| params | `zip_code` for `zip` (suggests the canonical name, aliases folded in), a missing required key, a wrong type, a value outside an enum (case-insensitive where the action is) |
| value rules | an http `path` without its leading `/`, two SQL statements in one `db_execute`; `db_assert_count` with no `COUNT(...)` is a warning |
| fields | an `element` on a block that resolves none, a selector in a site block's `extra` |
| domain | a step `domain` that is not the block's own |
| `when` | an unknown condition, with a suggestion; a domain condition in a flow with no step in that domain; a `when` that is not an object |
| `parallel` | a sub-step that changes state, or acts on another domain |

A rule is a function on the `Param` plus the words for it (`rule_doc`), which
is what the book prints and what the issue's `fix` says; the function itself
stays out of the catalog. Two tests keep the declarations honest:
`test_action_params_declared.py` reads each `_execute` and fails on a key it
reads but does not declare, and `test_flow_building.py` validates every shipped
workflow, recipe and block example against the catalog and the JSON Schema.

A step's `domain` is optional: the tools write it, `validate` checks it, and
nothing routes on it — the action already says where it runs. The run's primary
domain is the first step's.

---

## Running a workflow, end to end

```mermaid
flowchart LR
    JSON["workflow.json"] --> PL["JsonFilePlanner<br/><i>substitutes variables{}</i>"]
    PL --> SC["list[StepConfig]"]
    SC --> SR["StepRunner.run()"]

    SR --> AF["ActionRegistry.create(name)"]
    AF --> AS["ActionStrategy.execute()"]
    AS --> POM["POM method"]
    POM --> ER["ElementResolver"]
    ER --> PW["Playwright"]

    SR -.notifies.-> OBS["StepObserver<br/>LoggingObserver"]
    SR -.records.-> REP["CompositeReporter<br/>Console · JSON · Allure"]

    style SR fill:#e8f0fe,stroke:#4285f4,color:#111
    style ER fill:#fce8e6,stroke:#ea4335,color:#111
```

`variables{}` are substituted at **plan time** by the planner. Values written into
`ExecutionContext` by earlier steps are substituted at **runtime** by `StepRunner`, which
is why `"limit": "{{gap}}"` resolves to whatever the previous step stored.

---

## One step's lifecycle

This is the loop that actually runs. Retry, healing and `continue_on_failure` live
here — **not** inside the actions.

```mermaid
flowchart TD
    S["next step"] --> W{"when guard?"}
    W -->|false| SKIP["status = skipped"] --> NEXT
    W -->|true| VARS["substitute runtime {{vars}}"]
    VARS --> CAP{"CAPTCHA on page?"}
    CAP -->|yes| FAILFAST["status = failed<br/>manual intervention"] --> NEXT
    CAP -->|no| DELAY["behaviour.inter_step_delay()"]
    DELAY --> TRY["action.execute()"]
    TRY --> OK{"passed?"}
    OK -->|yes| SHOT
    OK -->|no| RETRY{"attempts left?<br/>step.retry"}
    RETRY -->|yes| TRY
    RETRY -->|no| HEALQ{"healer on<br/>and step.heal != false?"}
    HEALQ -->|no| HARD
    HEALQ -->|yes| HEAL["heal loop"]
    HEAL --> HOK{"healed?"}
    HOK -->|yes| SHOT
    HOK -->|no| HARD{"continue_on_failure?"}
    HARD -->|true| SHOT
    HARD -->|false| STOP["hard stop — run ends"]
    SHOT["auto-screenshot unless<br/>the action took one"] --> NEXT["record + notify observers"]

    style HEAL fill:#fef7e0,stroke:#fbbc04,color:#111
    style STOP fill:#fce8e6,stroke:#ea4335,color:#111
```

Step-level controls — `when`, `retry`, `retry_delay_ms`, `continue_on_failure`, `heal`,
`heal_assert`, `skip_screenshot` — are documented with their defaults in the
[README](README.md#step-controls). Flow-level defaults pass down to every step; a step
always wins over the flow.

---

## Action execution — the template method

`ActionStrategy.execute()` is the **only** path into an action. Engine actions and glue
actions share it; neither may override it.

```mermaid
flowchart TD
    E["execute(page, step, resolver, context, behaviour)"] --> C["context ?? ExecutionContext()"]
    C --> PRE["pre_execute(page, step)"]
    PRE --> X["_execute(page, step, resolver, ctx, behaviour)"]
    X --> POST["post_execute(page, step, result)"]
    POST --> R["StepResult"]

    style X fill:#e6f4ea,stroke:#34a853,color:#111
```

`_execute` is the subclass's slot and takes five parameters, with `behaviour` defaulting
to `None` — nested dispatch (`for_each_item`, `ensure_login`, `parallel`, `paginate`) may
not have one to pass.

Overriding `execute()` silently disables the hooks and context defaulting. That bug
shipped once already; `stepper/tests/unit/test_action_template_method.py` now fails if it
returns.

`GlueAction` adds two helpers on top:

| Helper | Guarantee |
|---|---|
| `_build_pom(cls, …, page=, resolver=, behaviour=)` | All three keyword-mandatory — a forgotten resolver is a `TypeError`, not a silently degraded run |
| `_driver(page)` | Wraps the page in `PlaywrightDriver`, imported lazily so glue has no top-level `poms` import |

**`StepResult` fields**

| Field | Meaning |
|---|---|
| `status` | `passed` · `failed` · `skipped` · `warned` · `healed` |
| `error` / `skip_reason` | Populated by failure / by a false `when` guard |
| `confidence` | Resolver confidence for the element that was acted on |
| `duration_ms` | Wall time including retries |
| `screenshot` / `screenshots` | Path, or all paths from multi-shot actions |
| `output` | Step-produced data, persisted to `results.json` |
| `heal_attempts` | `0` when no healing was needed |
| `healed_element` | `{original, healed}` cfg pair |

Action catalogues live in one place each: engine actions in the
[README](README.md#engine-actions), site actions in
[site-actions.md](.claude/rules/site-actions.md).

---

## Element resolution cascade

Strategies are tried in ascending `priority`. Phase 1 is free and deterministic; Phase 2
is local and costs ~30ms; Phase 3 costs money. The cascade stops at the first
**unique** match.

```mermaid
flowchart TD
    CFG["Locator.to_cfg()"] --> P1

    subgraph P1["Phase 1 — deterministic, free"]
        direction TB
        R10["10 · role + name"] --> R20["20 · label"] --> R30["30 · placeholder"]
        R30 --> R40["40 · text"] --> R50["50 · id"] --> R60["60 · css"] --> R70["70 · xpath"]
    end

    P1 --> U{"exactly<br/>1 match?"}
    U -->|yes| ACT["act — confidence from CONFIDENCE_MAP"]
    U -->|"0 or 2+"| P2["Phase 2 — SemanticResolver (80)<br/>MiniLM-L6-v2, local, ~30ms<br/>cosine similarity vs element text"]

    P2 --> S{"score ≥ 0.80<br/>and unique?"}
    S -->|yes| ACT
    S -->|no| P3["Phase 3 — AIPickResolver<br/>Groq → Gemini → Claude"]

    P3 --> A{"confidence ≥ 0.70?"}
    A -->|yes| ACT
    A -->|no| FB["fall back to top semantic result"]

    style P1 fill:#e6f4ea,stroke:#34a853,color:#111
    style P2 fill:#fef7e0,stroke:#fbbc04,color:#111
    style P3 fill:#fce8e6,stroke:#ea4335,color:#111
```

Priority order mirrors Playwright's own locator guidance, and the confidence assigned to
a hit reflects how well that strategy survives a redesign:

| Strategy | Priority | Confidence | Why there |
|---|---|---|---|
| `role` + `name` | 10 | 0.95 | Accessible name — survives restyling and DOM moves |
| `label` | 20 | 0.93 | Associated `<label>`, semantically stable |
| `placeholder` | 30 | 0.90 | Visible input hint |
| `text` | 40 | 0.85 | Can match non-interactive elements |
| `id` | 50 | 0.82 | Unique, but fragile when ids are generated |
| `css` | 60 | 0.75 | Implementation detail — breaks on class refactors |
| `xpath` | 70 | 0.70 | Encodes the DOM shape; breaks first |
| semantic | 80 | actual score | Phase 2 |
| visual-AI | 90 | model score | Last resort |

Below `CONFIDENCE_WARN` (0.50) `_interact` refuses to act; between 0.50 and
`CONFIDENCE_AUTO` (0.80) it acts and logs a warning.

**Zero-selector mode:** a cfg with no recognised element key falls through to keyword-fuzzy
→ accessibility-semantic → AI pick, driven purely by the step's description.

Full rules: [resolver-cascade.md](.claude/rules/resolver-cascade.md)

---

## Self-healing cascade

Healing runs only after retries are exhausted. Every stage before the AI is free.

```mermaid
flowchart TD
    F["step failed / element not found"] --> CACHE{"HealCache hit?"}
    CACHE -->|"yes — 0 tokens"| REPLAY["replay healed step<br/><i>nested runner, healer off</i>"]
    REPLAY --> RG{"passed?"}
    RG -->|yes| HEALED["status = healed"]
    RG -->|"no — stale"| BRIDGE
    CACHE -->|no| BRIDGE{"VisualBridge check"}

    BRIDGE -->|hidden| SCROLL["inject scroll_to"] --> SG{"passed?"}
    BRIDGE -->|disabled| WAIT["inject wait"] --> WG{"passed?"}
    BRIDGE -->|neither| SNAP
    SG -->|yes| HEALED
    SG -->|no| SNAP
    WG -->|yes| HEALED
    WG -->|no| DEAD["failed — element disabled"]

    SNAP["DOMSnapshotCascade.capture()"] --> B1["Phase 1 — MiniLM bi-encoder ~30ms<br/>score all ~50 interactive elements"]
    B1 --> TOP5["top 5 candidates"]
    TOP5 --> B2["Phase 2 — cross-encoder re-rank ~50ms<br/>reads (query | element) as one string"]
    B2 --> D{"score"}
    D -->|"≥ 0.85 unique — 0 tokens"| HEALED
    D -->|"≥ 0.85 ambiguous"| AI30["AI · ~30 tokens"]
    D -->|"0.50 – 0.85"| AI100["AI · scoped DOM · ~100 tokens"]
    D -->|"< 0.50"| AI400["AI · full ARIA snapshot · ~400 tokens"]
    AI30 --> APPLY
    AI100 --> APPLY
    AI400 --> APPLY
    APPLY["replacement step<br/>+ heal_assert if declared"] --> HEALED

    style HEALED fill:#e6f4ea,stroke:#34a853,color:#111
    style DEAD fill:#fce8e6,stroke:#ea4335,color:#111
```

A successful heal writes back to `HealCache`, so the next run takes the zero-token path.
Suggestions are also written to `reports/<run>/heal_suggestions.json`, which
`--apply-heals` folds back into the workflow JSON after a diff.

Opt a step out with `"heal": false`. Verify a heal actually landed with
`"heal_assert": {"url_contains": "/inventory"}`.

---

## BrightSky verification

`stepper/brightsky/` is an adapter, not a site: `python3 -m stepper brightsky verify
<slug> | --all-unverified` fetches BrightSky workflow versions with a bridge token, maps
them to strict stepper steps, runs them through the normal pipeline, and reports each run
back. Usage and exit codes are in the README.

```
 CLI: brightsky verify <slug> | --all-unverified        cli.py
   │ argv
   ▼
 verify.py  verify_slug / verify_all_unverified
   │ GET detail / queue          ▲ RunReport, Proposal
   ▼                             │
 client.py  BrightSkyClient ─────┘  urllib, 1 retry
   │ WorkflowDetail (models.py, config.py)
   ▼
 mapping.py  map_version ──► MappedWorkflow
   │ StepConfigs + expectations      └─► UnmappableStep ──► failed report
   ▼
 executor.py  PipelineExecutor | EngineExecutor
   │ prepare_run ─► build_pipeline ─► execute_pipeline
   │   RecordingResolver (tier)  ExpectationHook (outcome)
   ▼
 StepRunner ── element not found ──► _run_heal_loop
   │   strict order, BrightSky runs only (strict_heal_order=True):
   │   free:     embed_direct (once, if the DOM gave a cfg)
   │   then capture(skip_direct=True): candidates with page content
   │   paid 1-2: cheap chain  (task "heal": groq/gemini/haiku)
   │   paid 3:   big model    (task "heal_big", Sonnet-class)
   ▼ StepResults
 ExecutedStep[] ─► verify.py: healed => report failed,
                   then propose(source, note)
                   targets.py target_from_element
```

- **Healed means failed.** A healed step is reported `outcome: "failed"` so the backend
  never auto-promotes a version that needed a heal; the healed steps are proposed as a
  new unverified version instead (source `stepper` for `embed_direct`/`heal_cache` heals,
  `haiku` for any AI rung).
- **Strict acting steps.** Every mapped `click`/`fill` has `extra.strict: true`, so a miss
  goes to the heal loop rather than to a description match that could click the wrong
  element.
- **The strict heal order is opt-in.** `StepRunner` and `RunConfig` default to
  `strict_heal_order=False`; only the BrightSky executors set it, so `run --heal N`
  heals as before.
- **The token is checked first.** `verify <slug>` makes one guarded call (the queue
  read) before the public fetch, so a rejected token exits 3 before a browser starts.

---

## Configuration

```mermaid
flowchart LR
    ENV[".env at repo root"] --> S["Settings"]
    YAML["config.yaml"] --> S
    DEF["defaults in config.py"] --> S
    CLI["--vars / --data / --show"] --> S
    S --> RUN["StepRunner + POMs"]
```

Precedence, lowest to highest: dataclass defaults → YAML → environment → CLI flags.
Each site exposes `load_settings()`; credentials and API keys come from the environment
and never from code. `.env` belongs at the repo root — both the engine and the examples
look there first.

---

## Reporting

`StepRunner` knows nothing about output formats. It notifies observers and hands each
`StepResult` to a reporter.

```mermaid
flowchart LR
    SR["StepRunner"] -->|"on_step_start / on_step_done / on_log"| OBS["StepObserver"]
    SR -->|record_step| CR["CompositeReporter"]
    CR --> C["ConsoleReporter"]
    CR --> J["JsonReporter → report.json"]
    CR --> A["AllureReporter → allure-results/"]
    CR --> T["RunReportReporter → reports/&lt;run&gt;/"]
```

| Artifact | Location |
|---|---|
| Allure results | `reports/allure-results/` |
| JSON report | `report.json` |
| Per-run folder | `reports/<timestamp>_<name>/` |
| Step results | `reports/<run>/results.json` |
| Heal suggestions | `reports/<run>/heal_suggestions.json` |
| Screenshots | `reports/<run>/screenshots/` |
| Run log | `reports/<run>/logs/run.log` |
| Performance data | `artifacts/performance.json` |

Adding a format means implementing `ReporterStrategy` and adding it to the composite —
no engine change.

---

## Extension points

| I want to… | Do this | Touches existing code? |
|---|---|---|
| Add a site (a web app) | New `poms/<site>/` + `stepper/sites/<site>/`, then `register.py` | No |
| Add an engine action | Subclass `ActionStrategy`, register in `build_default_registry()` | One line |
| Add a site action | Subclass `GlueAction` inside a `PageModule`, register it | No |
| Add a resolver strategy | Implement `ResolverStrategy`, give it a priority, add to the chain | One line |
| Add a report format | Implement `ReporterStrategy`, add to the composite | One line |
| Add a planner | Implement `Planner`, inject at `StepRunner` construction | No |
| Swap the browser adapter | Implement `IBrowserDriver`, pass it to `set_driver_factory()` | No |
| Add a domain (non-browser) | New `domains/<name>/register.py` calling `register_domain()` | No |
| Add a `when` condition | Register it in the domain's `conditions()`; its docstring's first paragraph is the book entry | No |
| Restrict a param's value | `Param(..., rule=fn, rule_doc="…")`, or `rule_severity="warning"` for a likely mistake | No |

The patterns behind these seams — Strategy, Template Method, Factory + Registry,
Observer, Chain of Responsibility, Adapter, Value Object, Mixin, Dependency Inversion —
are catalogued with their locations in
[design-patterns.md](.claude/rules/design-patterns.md).

For the engine's internal responsibility map, see
[stepper/engine/ARCHITECTURE.md](stepper/engine/ARCHITECTURE.md).
