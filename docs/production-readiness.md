# Stepper production readiness plan

**Proposed for review · baseline `a9e3e8f` · no runtime changes**

Stepper owns workflow execution, local process cleanup, reports, packaging and the public CLI and MCP interfaces. The release gate runs entirely from this repository. Start with one approved, read-only workflow in a clean installation. Enable writes only where the recovery policy has been tested.

[Jobatarium](job-runners.md) is an optional external MCP client. Queue scheduling, leases, remote retries, artifact delivery and fleet management belong to the caller. Stepper must run and release without a queue, an external account or changes to any client. All S items below are proposals.

## Starting point and scope

- [Job mode](job-runners.md) already rejects caller environment overrides, limits domains and returns a completed assertion failure as a report. [The MCP wrapper](../stepper/mcp_server.py) currently turns both preflight failures and timeouts into tool errors. A queue cannot infer whether an external action happened from that error alone.
- [The agent API](../stepper/agent_api.py) tags child runs, locates their reports and uses a blocking subprocess with a timeout. Preserve the report isolation tests. Add evidence that stopping the MCP parent also stops its managed descendants.
- [The runner](../stepper/engine/runner/step_runner.py) supports retries and healing inside a workflow. Review these alongside queue retries. A single queue attempt can perform an action more than once.
- Verify compatibility using the installed wheel and an explicit protocol check. A checkout's version alone cannot establish what an operator executed.

**Sequence** Implement S1 first. Build S2 and S3 against its fixtures, then verify the installed wheel in S4. Add S5 tests with each change. Keep CLI, plain MCP and existing job mode compatible. Defer new domains and broader automation permissions.

## S1 · P0 · Define the attempt boundary and outcome contract

**Owner** Python MCP and agent API. **First change** add failing examples to [job mode tests](../stepper/tests/unit/test_job_mode.py) that distinguish a validation refusal, timeout after a write and finished assertion failure.

1. Define a Stepper-owned v1 JSON schema and examples under `stepper/tests/fixtures/job_contract/v1/`. Use an explicit local startup setting to opt into v1. Preserve the current response format by default and reject unsupported versions before starting a flow.
2. Add an immutable execution context shared by CLI and MCP. Generate a unique attempt ID locally. Generate an operation ID for a new run and allow a trusted launcher to supply a stable one for repeat attempts. Bind it to the local project, workflow revision and approved inputs. Keep external correlation IDs optional and separate from authorization. Reject conflicting identities.
3. Adapt `job_run_flow` and `job_answer` to emit the v1 envelope when enabled. Include contract version, operation and attempt IDs, installed engine version, workflow revision, nullable run ID, outcome, reason code and sanitized report. Return structured refusals for expected errors. Keep queue-specific fields outside this schema.

4. Preserve [step semantics](statuses-and-exit-codes.md). Classify a finished run using its report, including failed assertions and verified heals. A timeout with a partial report remains interrupted. A missing or unverifiable report can never imply a pass.
5. Save a bounded, redacted local receipt with an atomic rename before returning control. Associate it with the exact attempt and child tag. Support local lookup by attempt ID even if the client disconnects. Never select a report solely because it is newest.

| Example | v1 outcome | Evidence |
|---|---|---|
| Invalid JSON or prohibited domain | `rejected` | Stable reason and validation path, no action launched |
| Assertion fails | `finished` | Original failed report and run ID |
| Timeout after submit | `interrupted` | Last known step and uncertain effect, no recommendation to replay blindly |
| Explicit stop | `cancelled` if a reply is possible | Partial receipt and stop reason |
| Caller disconnects | `interrupted` if a reply is possible | Record cleanup evidence and any uncertain effect locally. |

**Acceptance** New and legacy fixtures both pass. A v1 refusal creates no browser or database session. A failing assertion retains its original status across CLI and MCP in E06. Unknown versions fail before execution in E05.

## S2 · P0 · Bound execution and prevent repeated external effects

**Owner** Runtime and action authors. **Depends on** S1.

### S2a · Cancellation and cleanup

- Refactor `_run_flow_process` behind a supervised child interface. Retain argv execution, run tags, the existing timeout bounds and partial report discovery. Capture bounded output without blocking on full pipes. Give the MCP parent a responsive control path during the blocking run.
- Have Stepper supervise the process group it creates. On POSIX track the group through shutdown and reap exited children. On Windows use a supervised job object or disable protected execution until equivalent cleanup passes. Never terminate a pre-existing attached browser. Exclude external attachments from the initial profile.
- Propagate stop requests through retry waits, parallel branches, hooks and healing. Close owned domain sessions in a finally path. Set a bounded shutdown grace period, then force termination and reap children. Test abrupt MCP parent death with an independent local supervisor. Require verified host containment for protected mode on platforms where Stepper alone cannot guarantee cleanup.
- Write an interrupted receipt when possible. Flag uncertain writes for manual review and suppress internal replay when evidence is missing. Preserve the initial failure when teardown also fails.

**Acceptance** Test stop during page navigation, a blocked action, retry sleep and report creation. Use process identities and an independent delayed-write probe to prove no owned descendant continues. Preserve an unrelated browser process. Cover E02 and E04.

### S2b · Replay policy inside the runner

1. Classify actions in the action registry as read-only, downstream-deduplicated or manual. Default unknown actions to manual. Derive the strictest policy across nested flows, conditionals, loops, parallel branches, hooks and indirect actions. Validate the expanded plan before opening sessions.
2. For deduplicated writes derive a stable key from local project identity, operation ID, immutable workflow revision and logical step occurrence. Include nested path, branch and stable iteration identity. Exclude attempt ID, timestamps and mutable secrets. Refuse replay when iteration identity cannot be reproduced.
3. Pass the key through a supported action adapter and require downstream enforcement. For UI actions with no such guarantee, disable automatic repeated submission, fallback clicks and healing after an uncertain effect. A successful selector match alone cannot establish a business outcome. Require an explicit postcondition or reconciliation.
4. Mark the operation uncertain if a protected write could have happened and a receipt is missing. Stop dependent work. Preserve evidence for the operator. For the first release hold the entire workflow when any unprotected write is possible. Do not resume partway without verified checkpoints.

**Acceptance** In E03 the fixture commits a write, then drops the response. Step retry, healing and a simulated caller retry with the same operation ID together produce exactly one downstream record for the deduplicated variant. The manual variant stops for review. Two intended loop iterations still produce two distinct records.

## S3 · P0 · Enforce local execution profiles

**Owner** Plan validation, domains and reporting. **Depends on** S1.

1. Define a versioned profile under operator control. Start with approved named flows, explicit action/domain lists, fixed destinations, typed variable allowlists, maximum runtime, step budget and artifact limits. Reject inline flows and unapproved custom code in the protected profile. Keep local development behavior separate.
2. Resolve and hash the approved workflow and referenced definitions once. Validate and execute the same immutable snapshot. Bind the profile revision and deployed action package to the manifest. Reject changes between validation and launch. Resolve variables before checking effective destinations and prevent overrides through config, redirects or nested actions. Document required host restrictions and refuse protected mode if the selected profile cannot be enforced.
3. Use separate attempt directories for reports, temporary flows, downloads, browser state and heal caches. Keep project code read-only. Grant only the credentials needed for the selected profile. Expose only approved MCP tools. Scope report reads to the authorized attempt or reject them.
4. Add a single export policy at `_bundle` and report serialization. Apply it to output tails, error messages, step data, traces, screenshots and ZIP members. Omit sensitive captures unless explicitly approved. Enforce byte and file limits before packaging. Reject links and paths outside the attempt root.
5. Document profile configuration in [job-runners.md](job-runners.md) with synthetic values. Provide one accepted read-only example and refusals for a changed destination, forbidden nested action and oversized artifact.

**Acceptance** Expand [report isolation tests](../stepper/tests/unit/test_job_report_isolation.py) with concurrent same-name runs, cross-attempt reads and secret canaries. Inspect extracted archive contents as well as MCP output. E05 and E08 must pass without relying on live credentials.

## S4 · P0 · Verify the deployed package and compatibility

**Owner** Packaging and CI. **Depends on** S1 and S3.

- Add a machine-readable local preflight to the installed CLI. Return package version, supported contracts, available domains, browser revision and profile validation results. Verify paths and imports using the installed Python interpreter. Avoid secret values. Use a nonzero exit for missing required capabilities.
- Build a wheel in CI, install it with the MCP and required domain dependencies in an empty environment outside the checkout, then run a local fixture through stdio. Record wheel digest, interpreter, dependency lock, browser build and fixture revision. Check package data, including fixtures and schemas required at runtime.
- Test a supported client fixture, an unsupported major contract, a missing browser and an old caller using legacy mode. Publish a compatibility manifest with the wheel. Refuse unsupported profiles without silently downgrading.
- Extend the existing [release gate](releasing.md) and CI checks. Keep version bumps and changelog edits in a separate release change. Verify rollback by reinstalling the previous compatible wheel into a fresh environment and reading prior receipts.

**Acceptance** E09 passes. A new machine can reproduce the approved wheel run without importing the source tree. Incompatible installations never begin protected work.

## S5 · P0 · Gate releases with a standalone test suite

**Owner** Stepper test maintainers. Use a temporary project, a loopback fixture server with a persistent write counter, a local CLI subprocess and a minimal MCP client over stdio. Build the client from public interfaces only. No queue service, sibling repository, live credentials or AI provider is required.

| Case | Inject locally | Required evidence |
|---|---|---|
| E01 | Repeat a trusted operation and then change its approved inputs | Stable operation ID, distinct attempt IDs, conflicting input refused |
| E02 | Close the MCP connection during a delayed action | Managed work stops, no late write, uncertainty retained where applicable |
| E03 | Commit a write and drop the response | One deduplicated effect across retries, manual variant stops for review |
| E04 | Cancel during navigation, retry sleep and report creation | No surviving managed child, unrelated processes intact |
| E05 | Invalid flow, forbidden nested action or unknown contract | Stable refusal before any domain opens |
| E06 | Failed assertion and separately a verified heal | CLI exit code and MCP report agree with the documented verdicts |
| E07 | Lose the client response or remove an artifact | Read the saved receipt without rerunning actions, report missing evidence |
| E08 | Concurrent same-name runs with secret canaries | No cross-attempt reads or secrets in exported data |
| E09 | Clean wheel install, legacy client and rollback | Supported calls work outside the checkout, unsupported versions fail before launch |

Run the focused tests first, then the full suite in the repository's test environment.

```bash
python -m pytest stepper/tests/unit/test_job_mode.py stepper/tests/unit/test_job_report_isolation.py -q
python -m pytest stepper/tests/unit/ -q
```

Add supervision and replay tests to the unit suite. Run browser fixtures and installed-wheel checks in separate CI jobs. Publish sanitized results with the Stepper commit, wheel digest and platform. A skipped required case blocks promotion for that platform. External integration smoke tests are optional and reported separately.

## Promotion, rollback and review

After E01–E09 pass, install the candidate wheel in a clean environment and run a read-only canary through both CLI and MCP. Simulate a lost receipt before enabling the first write. On duplicate effects, leaked output, incorrect verdicts or orphaned processes, disable new protected runs, stop managed work and preserve receipts. Reinstall the last compatible wheel and profile, repeat E09 and reconcile uncertain effects before resuming.

**Questions for review** Which actions can prove downstream deduplication? Can a custom action bypass the profile? Who owns a child after the MCP parent dies? Is every branch of retry and healing covered by the same policy? Which platforms have demonstrated containment?

**P1 after P0** Add workflow revision history and diffs, structured per-step timing, links between run and attempt, and diagnostics for timeouts and cleanup. Run a standalone 72-hour soak with 1,000 deterministic runs and zero unexplained failures.

**P2** Add healing review and approval history, operator tooling and new domain certification. Require the same cancellation, isolation and replay tests before allowing each new domain in protected mode.
