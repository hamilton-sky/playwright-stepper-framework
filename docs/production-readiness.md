# Stepper production readiness plan

**Proposed implementation sequence after the [independent review](production-readiness-review.md) of [24dc1d9](https://github.com/hamilton-sky/playwright-stepper-framework/commit/24dc1d9).** No release gate below is marked complete. The [review prompt](production-readiness-review-prompt.md) and [original plan](https://github.com/hamilton-sky/playwright-stepper-framework/blob/24dc1d9/docs/production-readiness.md) remain available for comparison.

## First release decision

Target one pinned wheel, one approved read-only workflow against a loopback fixture, one contained host configuration and one active attempt per protected instance. Verify the same outcome through the CLI and MCP. Keep ordinary local authoring, plain MCP and existing job mode compatible. Make protected execution an explicit startup choice.

The first [protected mode](protected-mode.md) reads APIs only. It loads no browser and no project code, so it needs no container to keep its rules. The host controls below are for browser flows, which are not part of it.

Stepper owns local execution, cleanup, evidence and packaging. [Jobatarium and other clients](job-runners.md) are optional. Leases, remote retries, scheduling and delivery remain outside Stepper. No release check requires a queue, sibling repository, external account or live AI provider.

**Start with evidence correctness and partial startup failures.** The review demonstrated that incomplete rows can produce a pass, an incomplete report can return normally through job mode, and a fake adapter can escape cleanup after acquiring a resource. These probes establish failure paths. Live browser leakage and production misattribution remain unverified.

## Implementation order

Each row is a separately reviewable change. Estimates from the review are engineering days for one familiar engineer and one supported host. The S identifiers retain their original meanings. S5 tests accompany every change.

| Order | Scope | Dependency | Estimate | Exit condition |
|---|---|---|---:|---|
| A | S1/S2/S5 regression fixtures | None | 2–3 | Reproducers distinguish the defects from environmental failures |
| B | S1 accurate verdicts and recoverable evidence | A | 4–7 | No incomplete or unrelated run can pass |
| C | S2a startup cleanup, then cancellation | A | 5–9 | Owned resources close even on failed setup or disconnect |
| D | S3 fixed read-only policy | A, integrate with B and C | 5–8 | Unapproved work is refused before execution |
| E | S4 installed wheel and S5 release evidence | Start harness after A, promote after B–D | 3–5 | E01–E09 and canary pass on the declared host |
| F | S2b optional writes | Separate decision after E | Estimate per adapter | Demonstrated downstream recovery |

## A · P0 · Reproduce before redesign

The coordinating run on macOS with Python 3.14 had 3,545 passes, five skips and five failures. One malformed-guard subprocess passed after adding the checkout to PYTHONPATH. Four lookup variants still failed. These counts describe the reviewed revision only.

1. Run the following in a clean test environment. Record interpreter, installation method, filesystem behavior and test IDs. Repeat the lookup cases on the target host and a second supported Python version. Compare the simulated permission failure with actual directory traversal. Determine whether the fixture, implementation or both need correction.
2. In [run attribution tests](../stepper/tests/unit/test_run_flow_attribution.py), cover matching and missing child tags on normal exit and timeout. Require the owned run or an explicit missing result. Never bundle a neighboring archive. Preserve the existing snapshot cases.
3. Recheck [the malformed guard](../stepper/tests/unit/test_run_refusals.py) outside the checkout with the installed candidate. Verify the expected refusal and zero actions. An import failure does not exercise the guard.
4. Add regression cases for two expected rows with one passing row, incomplete job output with exit 1, and an adapter raising after acquisition. Include controls for a complete failed assertion, deliberate skip, successful open and simultaneous setup and cleanup errors. Capture failures before fixes and merge each regression with its fix.

```bash
python -m pytest -q stepper/tests/unit/test_run_flow_attribution.py stepper/tests/unit/test_run_refusals.py
python -m pytest -q stepper/tests/unit/test_job_mode.py stepper/tests/unit/test_job_report_isolation.py
python -m pytest -q stepper/tests/unit/
```

## B · S1 · Make outcomes trustworthy

1. Correct attribution first in [agent_api.py](../stepper/agent_api.py). Retain child tags, launch metadata and exclusion of preexisting runs. Require unambiguous ownership before reading or exporting evidence. Report a lookup failure explicitly.
2. Update the [reporter](../stepper/engine/reporter/run_report_reporter.py) and report reader. Write final results before publishing a terminal marker. Validate readable rows, reported totals, required assertions and process exit together. Use the reporter's actual row semantics for nested and skipped steps. A progress snapshot alone cannot prove completion.
3. Separate lifecycle, workflow verdict, evidence availability and cleanup in the [MCP adapter](../stepper/mcp_server.py). Reuse existing reports and [exit semantics](statuses-and-exit-codes.md). Preserve legacy response shapes and handle incomplete runs explicitly. Version only the opt-in external envelope. Test old consumers before changing error handling.

| Observation | Required interpretation |
|---|---|
| Complete failed assertion, CLI exit 1 | Finished workflow with failed verdict |
| Invalid input before launch | Rejected, no session opened |
| Missing terminal proof after spawn, timeout or conflicting exit | Interrupted or uncertain, never passed |
| Optional capture missing after verified completion | Preserve verdict and mark evidence degraded |
| Teardown failure | Preserve original diagnosis, record cleanup failure and block reuse until safe |

4. Generate a local attempt ID before validation. Allow a trusted launcher to supply a scoped lookup reference known before dispatch. Persist a bounded pending record before spawn and atomically finalize the receipt before replying. Refuse ambiguous reference reuse. If persistence fails before launch, stop. After a crash, return unresolved state without restarting work. Scope reads to the authorized project and enforce retention and quotas. Operation IDs are optional for reads.

## C · S2a · Own startup and shutdown

- First make [session acquisition](../stepper/engine/session.py) and [web setup](../stepper/domains/web/session.py) exception-safe. Release each acquired resource in reverse order if the next acquisition fails. Test Playwright startup, browser, context and page boundaries independently. Make close idempotent and preserve borrowed resources.
- Supervise the child launched by `_run_flow_process`. Keep bounded output, argv execution and child tags. Deliver cancellation outside the blocked MCP call. Propagate it through [the runner](../stepper/engine/runner/step_runner.py), retry sleeps, parallel work, hooks and reporting. Stop admitting new steps on cancellation.
- Track the owned process group and use a bounded grace period before forced termination and reaping. Require independent host containment for abrupt parent death. Exclude attached browsers. Disable protected mode on any platform lacking demonstrated containment. Never terminate unrelated processes.

## D · S3 · Enforce one read-only deployment

- In [bootstrap](../stepper/bootstrap/infra.py) and [the pipeline](../stepper/bootstrap/pipeline.py), select a fixed trusted configuration before discovering or importing project code. Pin the workflow, definitions and action package. Validate and run the same snapshot. Reject unknown plugins, hooks, generated actions, inline flows, unapproved nesting, writes, healing and fallback submissions.
- Permit only reviewed read-only actions and typed inputs. Check effective destinations at use, including redirects. Require host controls for egress, process isolation, credentials and quotas. Refuse startup if required controls are unavailable. A Python allowlist cannot isolate arbitrary imported code.
- Reject concurrent admission explicitly. Keep temporary files, downloads, profiles, caches and reports private per attempt. Minimize inherited environment and prevent sensitive inputs from entering argv. Restrict MCP tools and report access to approved operations.
- Apply [redaction](../stepper/engine/reporter/redact.py) before returning errors, logs, output tails or exports. Disable captures by default. Limit file count, bytes and retention. Reject links and paths outside the owned directory, including separately listed screenshots. Clean up abandoned scratch data without deleting pending evidence.

## E · S4 and S5 · Verify the installed release

Build through the existing [release process](releasing.md). Install the exact candidate with MCP into a fresh environment outside the checkout and remove source-path overrides. Verify import locations, packaged resources, installed preflight, browser availability and public stdio behavior. Record wheel digest, commit, interpreter, dependencies, browser revision, host containment and configuration digest. Keep runtime resources out of test-only directories.

Add these gates to [CI](../.github/workflows/ci.yml) and require evidence for the same candidate before [publication](../.github/workflows/publish.yml). Use synthetic data, a local CLI subprocess, a minimal MCP client, a loopback server with a delayed request counter and independent process observations.

| Case | Required first-release evidence |
|---|---|
| E01 | Distinct attempt IDs, scoped lookup known before dispatch, no cross-run or inaccessible archive attribution |
| E02 | Close stdio during a blocked action. No owned survivor after a proposed five-second grace, no later request through the probe deadline |
| E03 | Reject write actions, nested writes and ambiguous retries before any side effect. Write recovery belongs to F |
| E04 | Interrupt setup, navigation, waits and reporting. Kill the parent separately. Verify cleanup, original error and unrelated process survival |
| E05 | Reject changed definitions, forbidden destinations, untrusted registration, unsupported contracts and invalid input before opening sessions |
| E06 | CLI and MCP agree on complete assertion failures and legacy verified heals. Protected mode refuses healing. Truncated, inconsistent or incomplete evidence never passes |
| E07 | Lose the reply after finalization and retrieve without rerunning. Distinguish missing capture, corrupt results, full disk and stale pending state after restart |
| E08 | Two isolated instances use identical names. Verify busy refusal within one instance, bounded exports, link rejection and no secret canaries in logs, responses or extracted archives |
| E09 | Run candidate outside the checkout, legacy and unsupported clients, missing browser, malformed guard and rollback to the prior wheel |

**Promotion** Require zero unexplained failures and no skipped required cases on the declared host. Document every unrelated skip. Run 100 consecutive deterministic read-only canaries with zero unexpected outcomes, zero surviving managed children, no open-handle growth after warm-up and disk use below quota. Retain sanitized evidence per build.

**Rollback** On wrong attribution, leaked output, unbounded growth, orphaned work or missing terminal evidence, stop admission, drain owned work and preserve records. Restore the prior verified wheel and configuration. If it cannot read receipts, keep a standalone reader and leave protected execution disabled. Recheck E09 before resuming the safe canary.

## F · Later milestone · Certify writes per adapter

Require a separate decision for each downstream system. Bind a stable operation ID to trusted scope, canonical inputs and workflow revision. Derive keys per logical occurrence, including branch and iteration identity. Exclude attempt-specific values. Reject conflicting reuse atomically. Require downstream atomic key-and-effect enforcement before allowing replay.

Extend E01 with racing requests and E03 with a lost reply after commit. Verify one effect across local and simulated caller retries, and two effects for two intended iterations. Stop for manual reconciliation after an uncertain unprotected write. A queue key or browser click alone cannot establish exactly-once effects.

**P1** Add revision history, structured diagnostics and a 72-hour soak with 1,000 deterministic runs. **P2** Consider additional hosts, configurable profiles and healing governance only after each capability has its own release evidence.
