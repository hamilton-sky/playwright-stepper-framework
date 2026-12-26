# Protected mode: only approved reads

Protected mode runs the flows you wrote down in one file, against one address, and refuses
everything else. Use it when somebody or something else decides when a flow runs, and must
not decide what it does.

It only reads an app's API: `GET` and `HEAD` requests, and checks of the answers. Browser,
database and Mac flows, sign-in, request headers and variables don't work in this mode. They
keep working in the ordinary ones.

## The approved file

```json
{
  "version": 1,
  "base_url": "http://127.0.0.1:8096",
  "folder": "/srv/stepper-protected",
  "flows": {
    "todos_answer": [
      {"action": "http_request", "description": "Ask for the todos",
       "extra": {"method": "GET", "path": "/todos"}},
      {"action": "http_assert_status", "description": "It answers", "extra": {"expected": 200}}
    ]
  }
}
```

| Key | What it is |
|---|---|
| `version` | Always `1` |
| `base_url` | The one address the flows may call. No user name or password |
| `folder` | A full path to a new folder. Reports go to `reports/` in it |
| `flows` | Each flow's steps, by name |
| `time_limit_s` | Seconds a run may take when a server started it, 5 to 3600 (60) |
| `max_steps` | Steps a flow may have, 1 to 500 (50) |
| `keep_runs` | Reports to keep, 1 to 10000 (200). Older ones are deleted when a run starts |

A step has an `action`, a `description` and `extra`, and no other key:

| Action | `extra` |
|---|---|
| `http_request` | `method` (`GET` or `HEAD`) and `path` |
| `http_assert_status` | `expected` |
| `http_assert_json` | `path`, and one of `equals`, `contains`, `length`, `exists` |

Keep the file where whoever starts the runs can't change it.

## Run a flow

```bash
stepper run todos_answer --approved /srv/approved.json
```

It exits 0 when every step passed, 1 when one failed or the run was refused, and 75 when
another run is going. No other option of `run` can be added.

To try it, start the todo app that comes with the source code:
`python stepper/domains/http/fixtures/server.py --port 8096`

## Serve the flows to an agent or a job queue

```bash
stepper mcp --approved /srv/approved.json
```

An MCP client, such as an AI agent or a queue's worker, starts this command. It needs the
`mcp` extra (`pip install 'playwright-stepper-framework[mcp]'`). It gets three tools:

| Tool | Takes | Answers |
|---|---|---|
| `list_flows` | nothing | each approved flow and what its steps do |
| `run_flow` | `name`, and `request_id` if you want safe retries | the status, and each step's status and error |
| `read_run` | `run_id` or `request_id` | the same, for an earlier run |

- Any other argument is an error, also one that ordinary Stepper takes, such as `variables`.
- A failed check is an answer. A run that was refused, was stopped or did not finish is a tool
  error, as in [job mode](job-runners.md), and so is one that ran past `time_limit_s`.
- The server reads the file when it starts, and doesn't start when something in it is wrong.
  If the file changes later, every run is refused until you restart the server.
- A `request_id` runs a flow once, [as in job mode](job-runners.md#asking-again-when-the-answer-was-lost).
  After the file has changed, an id that was used before is refused.
- Answers hold no log, no folder and no flow. When a run doesn't start, the reason is in the
  server's own output.
- A run doesn't get the server's environment, only what Python needs to work.

## What it does for you

- The whole file is checked first. One wrong step in any flow refuses the file, and every
  problem is listed. Nothing is sent.
- Nothing of a project is loaded: no `register.py`, no saved flow, no `.env`.
- A redirect is an answer, and is not followed. Proxy settings are not used.
- One run at a time in a `folder`. A second one is refused.
- What the app answered is not in the output or the report. A failed check says what was
  expected and, for a status, which code came.

## What it does not do

- **Know that a `GET` is harmless.** An app can change data on a `GET`. You approve the paths.
- **Hide what is in the approved file.** Paths and expected values are in the report.
- **Replace a container.** It limits what a flow does, not the memory or processor time it
  uses, and not what other programs on the machine do.
- **Protect against someone who can change the approved file, Stepper or Python itself.** Start
  it with the `stepper` command. `python -m stepper` also loads Python files from the folder
  it is started in.
