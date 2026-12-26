# Stepper Agent Guide

Open this guide from an installed Stepper:

```bash
stepper book start-here
```

Stepper runs JSON workflows. Each step names a **block** (a registered
action) and supplies its **params**. Use the catalog to find blocks and check
their parameter types before authoring steps.

```bash
stepper book contents
stepper blocks click --domain web
stepper book block/click
stepper book tools
```

The contents and block search reflect the registry in your current setup.
The tools chapter lists the shipped tools. For a tool's arguments and
results, open its chapter, for example with `stepper book tool/make_step`.
Generated tool chapters can show source-checkout commands such as
`python stepper/main.py`. For an installed copy, use the CLI column in
**Where the tools are** below. For example, to validate a shipped workflow,
run `stepper validate --json noop_smoke`.

## Choose tools your host provides

- If your host runs shell commands, use the installed `stepper` CLI. Edit
  workflow files with your host's file tools and check them with `stepper validate`.
- If your host can call Python in the environment where Stepper is installed,
  import `stepper.agent_api`. It offers structured discovery, step building,
  validation, saving, execution and report reading.
- Use local stdio MCP only with a host and Stepper project you trust. If the
  host supports it, install the optional `mcp` extra
  (`pip install 'playwright-stepper-framework[mcp]'`) in the server's
  environment and configure the host to launch `stepper mcp` over stdio. The
  server uses the configured Stepper project and the permissions of the
  account that launches it. The host can read and replace saved workflows,
  run saved or inline workflows, read run reports, and view screenshots as
  images.

## What ships and what needs credentials

The wheel ships the engine, CLI, Python agent API, built-in domains
(web, db, http, mac and noop), shared POM base classes, and the book's
chapters and recipes. The example site projects live in the source
repository under `stepper/sites/`, with page objects under `poms/`.
Site blocks appear in the catalog when their site is registered.

A JSON workflow can run without AI provider keys when its steps and run
options need no provider capabilities. To run the shipped `noop_smoke` workflow
without a browser or provider keys, initialize a project first. Replace `<folder>`
with your project folder, then run from that folder or set `STEPPER_HOME` to its
path.

```bash
stepper init <folder> --no-browser
cd <folder>
stepper run noop_smoke
```

Individual sites and domains may still need their own configuration or credentials.

For natural-language planning with `stepper run --task`, install the optional
`ai` extra (`pip install 'playwright-stepper-framework[ai]'`) and make
`ANTHROPIC_API_KEY` available to Stepper. The planner uses the Anthropic SDK
to call Claude.

## The five rules

1. **Look before you build.** `find_blocks` with a few words of what you need,
   then `book block/<name>` for anything you have not used before.
2. **Build steps with `make_step`.** It fills `domain`, puts params under
   `extra`, and tells you at once what is wrong with that one step.
3. **Validate the whole flow with `validate_flow`** before you save it. An
   `error` is a flow that will not run as written; a `warning` will run.
4. **Save with `save_flow`.** It validates again, writes the file into the
   right component's `workflows/` folder, and refuses to overwrite unless you
   pass `replace: true`.
5. **Never put a selector in a site block's step.** Site blocks (`sd_`, `ol_`,
   `pt_`, `ti_`, `pathly_`) find their elements in POM Locators. Only engine
   blocks (`click`, `fill`, `assert_visible`, …) take an `element`.

## Chapters

| id | Read it when | Tools |
|---|---|---|
| `contents` | you want the live list of domains, components and block counts | `book` |
| `start-here` | you are new — this page | `book` |
| `rules` | before you save your first flow | `book` |
| `types` | a param's type is unclear (`context_key`, `dot_path`, …) | `book` |
| `conditions` | a step should run only sometimes (`when`) | `book`, `make_step` |
| `domain/<name>` | you are working in one domain (web, db, http, mac, noop) | `book`, `find_blocks` |
| `site/<name>` | you are automating one web app (saucedemo, openlibrary, …) | `book`, `find_blocks` |
| `block/<name>` | you are about to use a block | `book`, `make_step` |
| `recipes` | you want a working skeleton to start from | `book` |
| `recipe/<name>` | you picked a recipe | `book`, `validate_flow` |
| `errors` | `validate_flow` returned an issue code you do not know | `book` |
| `tools` · `tool/<name>` | you want to know what a tool takes and answers | `book` |

A registered block, domain or site name also works as a chapter ID. Try
`stepper book click`.

## Run it, read why it failed, fix it

1. **`list_flows` before you build** — a flow that does what you need may
   exist. `ready: false` means it is valid but a domain it uses cannot open on
   this machine; `not_ready` says what is missing.
2. **`run_flow`** runs a saved flow and answers with its report. Pass
   `variables` for its `{{name}}` values and `env` for what a domain reads
   (`STEPPER_HTTP_BASE_URL`, `SAUCEDEMO_BASE_URL`, …). `ran: false` means it
   never started; `output_tail` says why. Send a `request_id` you make up, and
   after a lost answer send it again: the flow runs once, and `read_run` finds it.
3. **On a failure, `read_run`**: `failures` names the step, its error and its
   screenshots. `view_screenshot` shows what the page looked like.
4. **Fix with `read_flow`**, edit, `validate_flow`, then
   `save_flow(..., replace: true)`, and run again.

## Where the tools are

Use the equivalent operations below for the interface your host supports.

| Task | MCP (`stepper mcp`) | CLI | Python (`stepper.agent_api`) |
|---|---|---|---|
| read the book | `book` | `stepper book <chapter>` | `book()` |
| search blocks | `find_blocks` | `stepper blocks <words> [--domain d]` | `find_blocks()` |
| build a step | `make_step` | Edit the JSON file | `make_step()` |
| check a flow | `validate_flow` | `stepper validate --json <name-or-path>` (or pass `-` for stdin) | `validate_flow()` |
| save a flow | `save_flow` | Save the JSON file | `save_flow()` |
| list flows | `list_flows` | `stepper list --json` | `list_flows()` |
| read a flow | `read_flow` | Open the JSON file | `read_flow()` |
| run a flow | `run_flow` | `stepper run <name-or-path>` | `run_flow()` |
| list runs | `list_runs` | `stepper runs [--flow f]` | `list_runs()` |
| read a run | `read_run` | `stepper runs <run_id>` | `read_run()` |
| see a screenshot | `view_screenshot` | Open `<report_dir>/screenshots/<name>` using the report directory and screenshot filename from `stepper runs <run_id> --json` | `screenshot()` |

`stepper schema --format json-schema` prints the workflow JSON Schema
for an editor or a structured-output model.
