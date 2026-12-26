# Production readiness, Stage D

## The choice that matters most

What may the first protected mode run?

This plan says: **only reads of an app's API**, over the `http` domain: `GET` and `HEAD` requests to one address, and checks of the answers. No browser, and nothing from the project folder is loaded. Then Stepper can enforce every rule by itself, on Linux, macOS and Windows.

What it costs: browser flows can't run protected yet, and neither can a flow that signs in, sends headers or takes variables. They all keep working in the ordinary modes.

The other way is to include browser flows now. A web page can call any address and can change data just by being opened, and Stepper can't stop that from inside. It would need a container with its own network rules, and protected mode would have to refuse to start without one. That can be a later stage, on top of this one.

`GET` is only a promise that nothing changes. An app can break it, so the owner still has to know the paths they approve.

## Goal

The owner writes down which flows may run and against which address. Stepper can then be started so that an agent or a job queue can run those flows and read their results, and nothing else.

This is step D of [the production readiness plan](../../docs/production-readiness.md).

## What was checked first

On `main` at a26346b, on Linux with Python 3.11, with a real MCP client and `stepper mcp --job --allow-domains http`, the strictest mode there is today.

| What a job can do | What happened |
|---|---|
| Send its own flow with a `POST` | It ran, and the app got the `POST` |
| Replace a saved flow with a `DELETE`, then run it by name | It was saved and ran |
| Choose the path through a variable | The app got `GET /admin/export` |
| Run an approved flow | It passed. Code from an unrelated site in the project folder was run too |
| Send two runs at once | Both ran side by side |
| Read the app's answer in the report | It is there in full. A 3 MB answer made a 6 MB report folder |

Two more: a variable's value shows in the computer's process list, and a file called `dotenv.py` in the current folder is run by `python -m stepper`.

The way below was tried in a throwaway copy. The approved flow passed. A `POST`, a variable in a path, a nested flow, `parallel`, a retry, a flow not in the file, a changed file and a second run at once were each refused with no request sent. A redirect was not followed, and the project's code was not loaded. The MCP half and Windows and macOS were not tried.

## How it looks

The owner keeps one file. The flows are written in it, so there is no other file that can change.

```json
{
  "version": 1,
  "base_url": "http://127.0.0.1:8096",
  "folder": "/srv/stepper-protected",
  "flows": {
    "health": [
      {"action": "http_request", "description": "Ask for the health page", "extra": {"method": "GET", "path": "/health"}},
      {"action": "http_assert_status", "description": "It answers", "extra": {"expected": 200}}
    ]
  }
}
```

`stepper run health --approved FILE` runs one by hand. `stepper mcp --approved FILE` serves them. Three optional settings are `time_limit_s` (60), `max_steps` (50) and `keep_runs` (200).

## Order

The work comes as two pull requests.

- PR 1: an approved file, and `stepper run --approved`
- PR 2: `stepper mcp --approved`, with its own small set of tools

## Done when

1. (PR 1) `stepper run health --approved FILE` runs the flow against the todo fixture and exits 0. A failing check exits 1 and reads `failed`. Test: `pytest stepper/tests/unit/test_protected_run.py`
2. (PR 1) Each of these is refused before any request, exits 1 and names the flow and step: a method other than `GET` or `HEAD`, a body, headers, `store_as`, a `{{name}}`, any action but `http_request`, `http_assert_status` and `http_assert_json`, an `include`, a nested flow, and any other step key such as `when`, `retry` or `heal`. The test counts the requests a real local server gets: none. Test: `pytest stepper/tests/unit/test_protected_policy.py`
3. (PR 1) An empty, damaged or wrong file is refused with every problem listed: an unknown key or version, the same key twice, no flows, too many steps, a relative `folder`, or an address that isn't http(s) or holds a password. `--approved` together with `--vars`, `--heal`, `--data`, `--task` or any other run option is refused too. Same file.
4. (PR 1) Nothing from the project is loaded: a `register.py`, a `.env` and a `dotenv.py` in the project and in `folder` are never run or read, and the answer to a redirect is not followed. Test: `test_protected_run.py`
5. (PR 1) One run at a time per `folder`. A second one, by hand or over MCP, is refused as busy and sends nothing. After the first run ends or is killed, the next one starts. Same file.
6. (PR 1) What the app answered is in no file of the report and not in the output, also when a check fails: the error gives the path, what was expected and the status code. Only the newest `keep_runs` reports stay, and no Allure files are written. Same file.
7. (PR 2) `stepper mcp --approved FILE` offers exactly `list_flows`, `run_flow` and `read_run`. `run_flow` takes a name and an optional `request_id`, nothing else. A run that did not finish is a tool error, as in job mode. By hand and over MCP, the same flow gives the same status and steps. Test: `pytest stepper/tests/unit/test_protected_mcp.py`
8. (PR 2) The server checks the file as it starts and refuses to start when line 2 or 3 fails. If the file changes later, runs are refused until the server is restarted. A `request_id` used before the change is refused, not run again. Same file.
9. (PR 2) The run gets only the environment it needs: a made-up secret in the server's environment is not in the run's. Answers hold only listed fields, with no log, file path or flow text. `read_run` refuses a run folder that is a link or holds one, and finds only runs in `folder`. Same file.
10. Without `--approved` nothing changes: the existing `test_job_mode.py`, `test_run_tools.py` and `test_http_domain.py` pass unedited. After each pull request `pytest stepper/tests/unit/` has no failures on Python 3.11 and 3.14, and the Windows job is green. The table above is run again in the new mode, and the pull request shows both outputs.

## Files

- `stepper/protected.py`: (PR 1) new, reads and checks the approved file, holds the one-run lock, builds the short list of actions and removes old reports. (PR 2) the environment of a run and the fields of an answer
- `stepper/cli.py`: (PR 1) `run --approved`, which skips `.env`. (PR 2) `mcp --approved`
- `stepper/bootstrap/pipeline.py`: (PR 1) a run can be given approved steps, and then registers only the approved actions
- `stepper/bootstrap/reporting.py`: (PR 1) leaves Allure out of a protected run
- `stepper/domains/http/session.py`: (PR 1) the client can be told to keep answers private
- `stepper/domains/http/actions.py`: (PR 1) error texts without the answer when it is private
- `stepper/agent_api.py`: (PR 2) starts an approved run through the same process and request id code as `run_flow`
- `stepper/mcp_server.py`: (PR 2) the three tools
- `stepper/tests/unit/test_protected_policy.py`: (PR 1) new, line 2 and 3
- `stepper/tests/unit/test_protected_run.py`: (PR 1) new, lines 1 and 4 to 6
- `stepper/tests/unit/test_protected_mcp.py`: (PR 2) new, lines 7 to 9
- `docs/protected-mode.md`: (PR 1) new, how to write the file, what is refused, and what it does not protect against. (PR 2) the server
- `docs/job-runners.md`: (PR 2) a link, and when to use which
- `docs/production-readiness.md`: (PR 1) says that the first protected mode reads APIs only
- `CHANGELOG.md`: (PR 1 and PR 2) one entry in each

## Not included

- Browser, database and Mac flows, writes, sign-in, request headers and variables. Each needs its own decision
- A container, or limits on memory and processor use. The readiness plan asks for them because of browsers and project code, and neither is loaded here. A run also starts no other program, so nothing can leave its process group, the case Stage C left open. A machine shared with strangers still needs a container
- Protection from someone who can edit the approved file or Stepper itself
- The UI and schedules: they stay as they are and don't offer protected mode
- A time limit for a run started by hand. `time_limit_s` counts for the server
- Release gates (Stage E), and running the MCP tests on GitHub. The `mcp` package isn't installed there, so the tests that need a real client skip there, as in Stage C. They are run by hand. The rules themselves are tested without it
- A version bump, so nothing here releases a new Stepper
- Stored data: the approved file is new, and no existing format changes
- Edit after create: the owner changes or removes a flow in the file and restarts the server. Old reports stay until `keep_runs` removes them

## The way chosen

A short list of what is allowed, checked before anything of the project is loaded. Everything not on it is refused, also things added to Stepper later.

The flows are inside the approved file. The server notes the file's fingerprint as it starts, and each run compares it with what it read, so the flow that was checked is the flow that runs.

Rejected: more switches on `--job`, such as "no inline flows" and "no saving". Each new feature would then be open until someone remembers to close it.

Rejected: pinning project flows by fingerprint, with their site code. Project code runs with all of Stepper's rights, so a check inside Stepper can't hold it back.
