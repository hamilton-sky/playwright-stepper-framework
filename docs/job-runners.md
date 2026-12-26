# Running Stepper from a job queue

`stepper mcp --job` serves Stepper's MCP tools to a **job runner**: a worker
that takes jobs off a queue, starts an MCP server for each one, calls one tool
and reports the answer back. [Jobatarium](https://github.com/zakaihamilton/jobatarium)'s
local worker is one; anything that speaks MCP over stdio works the same way.

```bash
python -m stepper mcp --job                          # every domain but mac
python -m stepper mcp --job --allow-domains web,http # narrower
```

A job may bring its own flow here, and use every tool the worker maps. To run only flows you
approved, and only reads of an API, use [protected mode](protected-mode.md) instead:
`stepper mcp --approved FILE`.

Only `run_flow` behaves differently in job mode:

| | plain `stepper mcp` | `stepper mcp --job` |
|---|---|---|
| run never started (no flow, invalid flow, domain not ready) | answer with `ran: false` | **tool error** — the job fails and the queue retries |
| run passed its `timeout_s` | answer with `timed_out: true` | **tool error** |
| run stopped half-way, or part of its report is missing | answer, `status: incomplete` | **tool error** naming the run id |
| run exited with an error, but no step in its report failed | answer, with its `exit_code` | **tool error** naming the run id |
| `request_id` whose run is still going or did not finish | answer with `ran: false` and the run id | **tool error** naming the run id |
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
send a request id, turn retries off in the queue, or check the report first.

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

## Cancelling, and losing the connection

A run does not outlive the call that asked for it. It stops when the client:

- cancels the call (`notifications/cancelled`). The server stays up for other calls, except
  with version 1 of the `mcp` package, whose server answers nothing after a cancelled call.
- closes the connection. The server stops the run and ends.
- kills the server, or the machine's owner does. The run notices and stops itself.

A stopped run starts no new step and closes its browser. If it has not ended after 5
seconds, for example because a step is stuck, it is ended by force with everything it
started. Its report reads `incomplete`, and `problem` says that it was stopped. Steps that
ran before the stop are not undone.

The same `request_id` is then refused with the run's id, because those steps may have acted.
Only a run that had finished before the connection was lost can still be fetched.

## Asking again when the answer was lost

Give each job a `request_id` that stays the same when the job is retried, such as the
queue's own job id: 8 to 64 letters, digits, `-` or `_`.

```json
{"name": "place_order", "variables": {"item": "42"}, "request_id": "job-7f3a9c21"}
```

The same id runs the flow **once**. When it is sent again:

| The first run | The second request gets |
|---|---|
| finished, passed or failed | its report, with `repeated: true` |
| is still going, or may still be starting | a refusal, with the run id once it is known |
| stopped half-way (`incomplete`) | a refusal with the run id: check what it did, then use a new id |
| never opened a report folder, so no step ran | a new run |
| had another flow, other variables or other settings | a refusal: use a new id |

A refusal is `ran: false` with a `code` and an `error`, and a tool error in job mode.
A failed run is an answer, so sending its id again does not run it again: use a new id
for that. Settings include `timeout_s` and, in job mode, whether the server has `--show`.

`read_run(request_id=...)` finds the same run without starting anything, also after the
server restarted. It adds `running`, which is true while the run is going.

Requests are kept in `reports/.requests/` for 30 days. A file holds the id, the flow's
name, the run's tag and id, how the run ended, the time and a salted hash of what was
asked, never a variable's value. After 30 days the same id starts a new run. Deleting a
run's report does not free its id, unless the folder was removed by hand after the server
that started the run had died.

On Windows, when a server dies just after it started a run, the same id is refused for
two minutes, because the run may still be starting.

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
