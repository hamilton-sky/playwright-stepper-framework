# Start here

Stepper runs workflows: JSON files whose steps each name one **block** (a
registered action) and give it **params**. You build a workflow by calling tools,
not by writing JSON from memory. Every block, param and type in this book is
generated from the code, so it cannot be out of date.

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

A bare block, domain or site name works as an id too: `book sd_checkout`.

## Run it, read why it failed, fix it

1. **`list_flows` before you build** — a flow that does what you need may
   exist. `ready: false` means it is valid but a domain it uses cannot open on
   this machine; `not_ready` says what is missing.
2. **`run_flow`** runs a saved flow and answers with its report. Pass
   `variables` for its `{{name}}` values and `env` for what a domain reads
   (`STEPPER_HTTP_BASE_URL`, `SAUCEDEMO_BASE_URL`, …). `ran: false` means it
   never started; `output_tail` says why.
3. **On a failure, `read_run`**: `failures` names the step, its error and its
   screenshots. `view_screenshot` shows what the page looked like.
4. **Fix with `read_flow`**, edit, `validate_flow`, then
   `save_flow(..., replace: true)`, and run again.

## Where the tools are

`book tools` lists every tool in the order the work uses them, and
`book <tool>` (e.g. `book run_flow`) gives one tool's arguments, pitfalls and
what to call next. The same functions, three ways:

| | MCP (`python -m stepper mcp`) | CLI (`python stepper/main.py …`) | Python (`stepper.agent_api`) |
|---|---|---|---|
| read the book | `book` | `book <chapter>` | `book()` |
| search blocks | `find_blocks` | `blocks <words> [--domain d]` | `find_blocks()` |
| build a step | `make_step` | — | `make_step()` |
| check a flow | `validate_flow` | `validate --json <name or ->` | `validate_flow()` |
| save a flow | `save_flow` | — | `save_flow()` |
| list flows | `list_flows` | `list [--json]` | `list_flows()` |
| read a flow | `read_flow` | `validate --json <name>` | `read_flow()` |
| run a flow | `run_flow` | `run <name>` | `run_flow()` |
| list runs | `list_runs` | `runs [--flow f]` | `list_runs()` |
| read a run | `read_run` | `runs <run_id>` | `read_run()` |
| see a screenshot | `view_screenshot` | the path from `runs <run_id>` | `screenshot()` |

`schema --format json-schema` prints the JSON Schema a workflow file follows,
for an editor or a structured-output model.
