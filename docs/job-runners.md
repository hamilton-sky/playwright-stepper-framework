# Running Stepper from a job queue

`stepper mcp --job` serves Stepper's MCP tools to a **job runner**: a worker
that takes jobs off a queue, starts an MCP server for each one, calls one tool
and reports the answer back. [Jobatarium](https://github.com/zakaihamilton/jobatarium)'s
local worker is one; anything that speaks MCP over stdio works the same way.

```bash
python -m stepper mcp --job                          # every domain but mac
python -m stepper mcp --job --allow-domains web,http # narrower
```

Only `run_flow` behaves differently in job mode:

| | plain `stepper mcp` | `stepper mcp --job` |
|---|---|---|
| run never started (no flow, invalid flow, domain not ready) | answer with `ran: false` | **tool error** — the job fails and the queue retries |
| run passed its `timeout_s` | answer with `timed_out: true` | **tool error** |
| run stopped half-way, or part of its report is missing | answer, `status: incomplete` | **tool error** naming the run id |
| run exited with an error, but no step in its report failed | answer, with its `exit_code` | **tool error** naming the run id |
| run finished with failed steps | answer, `status: failed` | answer, `status: failed` — the job succeeded; the report says what broke |
| `env` from the caller | sets the run's environment | **refused** — set it in the worker's config |
| domains | any | `--allow-domains` (default `web,http,db,noop`) |
| browser window | `show` from the caller | headless, unless the server runs with `--show` (the worker's config decides) |
| answer | the run's report | the report as `structuredContent`, plus `artifacts` and a `name` on each step |

Why a failed test is not a failed job: a queue retries failed jobs (Jobatarium
five times by default), and re-running a real bug five times tells you nothing
new. A run that never started is the case worth retrying.

A run that timed out or stopped half-way also fails its job, so a queue that
retries will repeat the steps that already ran. For a flow that writes something,
turn retries off in the queue, or check the report first.

Why `env` is refused: whoever can submit a job would otherwise choose the base
URL a flow logs in to, and the credentials it sends there. The machine's owner
decides that, in the worker's config.

Why mac is off by default: `mac_run_script` runs AppleScript on the machine.
It still needs `confirm: true` in the flow, but in job mode the flow can come
from the job itself.

## External integration boundary

Stepper runs the flow and returns its report. The external client controls scheduling, lease renewal, retries and artifact delivery. Jobatarium is one example. Its deployment and release cycle are independent of [Stepper's production readiness plan](production-readiness.md).

For an optional compatibility check, run a local read-only fixture through a configured client. Compare its report with a direct Stepper run, then repeat with a deliberately failing assertion. Check that the client preserves the failed workflow verdict even though the tool returned a report. Use synthetic data and inspect exported artifacts before sharing them.

A timeout or lost connection can follow a successful write. Check the run report and the destination before submitting that operation again. The proposed v1 response format in the plan is future work. Existing clients can continue using the interface documented here.

## Running a flow that is not saved

`run_flow` takes `flow`: a workflow object, a list of steps, or either as JSON
text. It is validated (an invalid flow is refused with each issue's path, code
and fix), written to a temporary `<name>.json`, run once, and filed under
`name` in `reports/`. Nothing is added to `workflows/`. This works without
`--job` too.

```json
{"name": "check_login", "flow": {"steps": [ ... ]}, "variables": {"base_url": "..."}}
```

## Artifacts

In job mode the answer carries

```json
"artifacts": [
  {"path": "/…/reports/<run_id>/report.zip", "name": "report.zip",
   "content_type": "application/zip", "bytes": 301369},
  {"path": "/…/reports/<run_id>/screenshots/step_01_sd_login.png", "name": "step_01_sd_login.png",
   "content_type": "image/png", "bytes": 104071}
]
```

`report.zip` holds the whole run folder: results, summary, step timings,
metadata, screenshots and `logs/run.log`. The paths are on the worker's
machine; uploading them is the worker's job.

## Jobatarium

In `jobatarium.worker.json` on the machine with Stepper and a browser:

```json
{
  "kind": "mcp",
  "serverId": "stepper",
  "command": "/path/to/venv/bin/python",
  "args": ["-m", "stepper", "mcp", "--job"],
  "cwd": "/path/to/stepper-project",
  "env": {
    "STEPPER_HOME": "/path/to/stepper-project",
    "SAUCEDEMO_BASE_URL": "http://127.0.0.1:8097"
  },
  "tools": [
    { "handler": "mcp.stepper.run_flow",   "tool": "run_flow" },
    { "handler": "mcp.stepper.list_flows", "tool": "list_flows" },
    { "handler": "mcp.stepper.read_run",   "tool": "read_run" }
  ]
}
```

Name each handler `mcp.<something>`: Jobatarium's New job form lists a worker's
handlers only when they start with `mcp.` (any name works over the API).
Map only the tools a job may call; `save_flow` stays unreachable unless listed.
Keep the worker's `concurrency` at 1 per browser machine.

A job:

```http
POST /api/jobs
Authorization: Bearer $JOBATARIUM_API_KEY
Idempotency-Key: sd-happy-2026-12-14

{"organizationId": "<org>", "handler": "mcp.stepper.run_flow", "targetWorkerId": "<worker>",
 "payload": {"arguments": {"name": "sd_happy_path",
                           "variables": {"base_url": "http://127.0.0.1:8097"}}}}
```

The job's result is the run's report. Jobatarium's worker logs its `status` and
one line per step from `structuredContent`. Uploading `artifacts` as the job's
output files needs the worker to do it; its server already accepts output
artifacts.
