# Stepper production readiness plan

**Proposed for review · baseline `a9e3e8f` · no runtime changes**

Read with the [Jobatarium plan](https://github.com/zakaihamilton/jobatarium/blob/main/docs/production-readiness.md), which owns the proposed v1 contract, rollout and E01–E09 test matrix. S and J identifiers denote proposed work items. Each S item includes an independently reviewable deliverable. The first release targets approved workflows on a managed worker with browser concurrency one.

## Starting point and scope

- [Job mode](job-runners.md) already rejects caller environment overrides, limits domains and returns a completed assertion failure as a report. [The MCP wrapper](../stepper/mcp_server.py) currently turns both preflight failures and timeouts into tool errors. A queue cannot infer whether an external action happened from that error alone.
- [The agent API](../stepper/agent_api.py) tags child runs, locates their reports and uses a blocking subprocess with a timeout. Preserve the report isolation tests. Add evidence that stopping the MCP parent also stops its managed descendants.
- [The runner](../stepper/engine/runner/step_runner.py) supports retries and healing inside a workflow. Review these alongside queue retries. A single queue attempt can perform an action more than once.
- The baseline package declares 0.3.4. A separately installed worker was observed using 0.1.6. Establish compatibility from an actual wheel and a protocol check. A source checkout's version alone cannot establish what the worker executed.

**Sequence** Start S1 with J1. Build S2 and S3 against the agreed fixtures, then S4 with J4. Add S5 tests in each change. Keep the existing CLI, plain MCP and legacy job handler compatible throughout. Defer new domains and broader agent permissions.

## S1 · P0 · Define the attempt boundary and outcome contract

**Owner** Python MCP and agent API. **Partner** J1. **First change** add failing examples to [job mode tests](../stepper/tests/unit/test_job_mode.py) that distinguish a validation refusal, timeout after a write and finished assertion failure.

1. Pin a copy of the agreed v1 schema and example payloads by Jobatarium commit and digest under `stepper/tests/fixtures/job_contract/v1/`. Add a fixture comparison check to prevent drift. Keep version selection explicit in worker-owned startup configuration. Do not infer it from arbitrary tool arguments.
2. Add a typed, immutable job context at the MCP boundary. Receive it through a worker-created private context file or inherited descriptor. Validate organization, job, operation, attempt, revision, profile and policy before resolving a flow. Refuse conflicting fields in the request. Never forward queue tokens to the engine.
3. Adapt `job_run_flow` and `job_answer` to emit a versioned structured envelope for negotiated calls. Keep the existing report intact inside it. Include contract version, operation and attempt IDs, actual engine version, workflow revision, nullable run ID, outcome, reason code and sanitized report. Let the worker add its own build identity. Return structured refusals for expected errors. A broken transport after dispatch gives the worker an uncertain result.
4. Preserve [step semantics](statuses-and-exit-codes.md). Classify a finished run using its report, including failed assertions and verified heals. A timeout with a partial report remains interrupted. A missing or unverifiable report can never imply a pass.
5. Save a bounded, redacted local receipt with an atomic rename before returning control. Associate it with the exact attempt and child tag. Keep the worker responsible for server acknowledgement and recovery. Never select a report solely because it is newest.

| Example | v1 outcome | Evidence |
|---|---|---|
| Invalid JSON or prohibited domain | `rejected` | Stable reason and validation path, no action launched |
| Assertion fails | `finished` | Original failed report and run ID |
| Timeout after submit | `interrupted` | Last known step and uncertain effect, no recommendation to replay blindly |
| Explicit stop | `cancelled` if a reply is possible | Partial receipt and stop reason |
| Lost parent or lease | `interrupted` if a reply is possible | Local cleanup evidence. Queue ownership remains with Jobatarium. |

**Acceptance** New and legacy fixtures both pass. A v1 refusal creates no browser or database session. A failing assertion retains its original status and creates one completed job in E06. Unknown versions fail before execution in E05.

## S2 · P0 · Bound execution and prevent repeated external effects

**Owner** Runtime and action authors. **Partner** J2. **Depends on** S1.

### S2a · Cancellation and cleanup

- Refactor `_run_flow_process` behind a supervised child interface. Retain argv execution, run tags, the existing timeout bounds and partial report discovery. Capture bounded output without blocking on full pipes. Give the MCP parent a responsive control path during the blocking run.
- Define how the worker stops the entire managed process group. On POSIX keep descendants inside the worker-owned group or register any separate group explicitly. On Windows use a supervised job object or disable protected execution until equivalent cleanup passes. Never terminate a pre-existing attached browser. Exclude external attachments from the initial profile.
- Propagate stop requests through retry waits, parallel branches, hooks and healing. Close owned domain sessions in a finally path. Use a bounded grace period inside J2's lease margin, then force termination and reap children. Worker supervision must cover an unresponsive Python parent. Test abrupt worker death with an independent process supervisor or host containment.
- Write an interrupted receipt when possible. On missing evidence let J1 hold uncertain writes. Preserve the initial failure when teardown also fails.

**Acceptance** Test stop during page navigation, a blocked action, retry sleep and report creation. Use process identities and an independent delayed-write probe to prove no owned descendant continues. Preserve an unrelated browser process. Cover E02 and E04.

### S2b · Replay policy inside the runner

1. Classify actions in the action registry as read-only, downstream-deduplicated or manual. Default unknown actions to manual. Derive the strictest policy across nested flows, conditionals, loops, parallel branches, hooks and indirect actions. Validate the expanded plan before opening sessions.
2. For deduplicated writes derive a stable key from organization, operation ID, immutable workflow revision and logical step occurrence. Include nested path, branch and stable iteration identity. Exclude attempt ID, timestamps and mutable secrets. Refuse replay when iteration identity cannot be reproduced.
3. Pass the key through a supported action adapter and require downstream enforcement. For UI actions with no such guarantee, disable automatic repeated submission, fallback clicks and healing after an uncertain effect. A successful selector match alone cannot establish a business outcome. Require an explicit postcondition or reconciliation.
4. Mark the operation uncertain if a protected write could have happened and a receipt is missing. Stop dependent work. Preserve evidence for the operator. For the first release hold the entire workflow when any unprotected write is possible. Do not resume partway without verified checkpoints.

**Acceptance** In E03 the fixture commits a write, then drops the response. Step retry, healing and queue replay together produce exactly one downstream record for the deduplicated variant. The manual variant stops for review. Two intended loop iterations still produce two distinct records.

## S3 · P0 · Enforce worker-selected execution profiles

**Owner** Plan validation, domains and reporting. **Partner** J3. **Depends on** S1.

1. Define a versioned profile under operator control. Start with approved named flows, explicit action/domain lists, fixed destinations, typed variable allowlists, maximum runtime, step budget and artifact limits. Reject inline flows and unapproved custom code in the protected profile. Keep local development behavior separate.
2. Resolve and hash the approved workflow and referenced definitions once. Validate and execute the same immutable snapshot. Bind the profile revision and deployed action package to the manifest. Reject changes between validation and launch. Resolve variables before checking effective destinations and prevent overrides through config, redirects or nested actions. Pair application checks with J3 host restrictions.
3. Use separate attempt directories for reports, temporary flows, downloads, browser state and heal caches. Keep project code read-only. Grant only the credentials needed for the selected profile. Expose only approved MCP tools. Scope report reads to the authorized attempt or reject them.
4. Add a single export policy at `_bundle` and report serialization. Apply it to output tails, error messages, step data, traces, screenshots and ZIP members. Omit sensitive captures unless explicitly approved. Enforce byte and file limits before packaging. Reject links and paths outside the attempt root.
5. Document profile configuration in [job-runners.md](job-runners.md) with synthetic values. Provide one accepted read-only example and refusals for a changed destination, forbidden nested action and oversized artifact.

**Acceptance** Expand [report isolation tests](../stepper/tests/unit/test_job_report_isolation.py) with concurrent same-name runs, cross-attempt reads and secret canaries. Inspect extracted archive contents as well as MCP output. E05 and E08 must pass without relying on live credentials.

## S4 · P0 · Verify the deployed package and compatibility

**Owner** Packaging and CI. **Partner** J4. **Depends on** S1 and S3.

- Add a machine-readable local preflight to the installed CLI. Return package version, supported contracts, available domains, browser revision and profile validation results. Verify paths and imports using the actual worker interpreter. Avoid secret values. Use a nonzero exit for missing required capabilities.
- Build a wheel in CI, install it with the MCP and required domain dependencies in an empty environment outside the checkout, then run a local fixture through stdio. Record wheel digest, interpreter, dependency lock, browser build and fixture revision. Check package data, including fixtures and schemas required at runtime.
- Test a supported pair, an unsupported major contract, a missing browser and an old caller using legacy mode. Provide the compatibility manifest to J4. Ensure the production handler fails closed instead of downgrading.
- Extend the existing [release gate](releasing.md) and CI checks. Keep version bumps and changelog edits in a separate release change. Verify rollback by reinstalling the previous compatible wheel into a fresh environment and reading prior receipts.

**Acceptance** E09 passes. A new machine can reproduce the approved wheel run without importing the source tree. Incompatible installations never begin protected work.

## S5 · P0 · Cross-project release evidence

**Owner** Stepper test maintainers. **Partner** J5 owns the two-worker harness.

| Stepper deliverable | Joint cases | Pass condition |
|---|---|---|
| Schema fixtures and producer identity checks | E01, E05 | Stable operation across attempts, mismatches rejected |
| Loopback inventory page and delayed write counter | E02, E03 | No stale action, duplicate count or silent replay |
| Child process probe and cancellation fixture | E04 | No surviving managed child or unrelated process termination |
| Deliberate failed assertion and verified healing fixture | E06 | Original verdict visible in both reports |
| Receipt replay and missing artifact fixtures | E07 | Delivery retry never calls the action again |
| Synthetic credential and file isolation fixtures | E08 | No cross-attempt data or retained secret |
| Wheel and legacy compatibility fixtures | E09 | Version mismatch detected before launch |

Run the focused tests first, then the full suite in the repository's test environment.

```bash
python -m pytest stepper/tests/unit/test_job_mode.py stepper/tests/unit/test_job_report_isolation.py -q
python -m pytest stepper/tests/unit/ -q
```

Add new supervision and replay tests to the unit suite. Run browser fixtures and the installed-wheel protocol checks in separate CI jobs. Publish sanitized evidence against both commit IDs. Keep deterministic local fixtures independent of external sites and AI providers. A green Python suite alone does not satisfy the joint gate.

## Promotion, rollback and review

Enable only the new handler on a dedicated canary after E01–E09 pass. Begin with read-only work. Simulate a lost receipt before enabling the first write. If a duplicate, leaked output, wrong verdict or orphan appears, pause claims, drain and preserve receipts. Restore the previous compatible pair. Hold uncertain operations until the downstream system confirms the result.

**Questions for review** Which actions can prove downstream deduplication? Can a custom action bypass the profile? Who owns a child after the MCP parent dies? Is every branch of retry and healing covered by the same policy? Which platforms have demonstrated containment?

**P1 after P0** Add workflow revision history and diffs, structured per-step timing, links between run and attempt, and diagnostics for timeouts and cleanup. Participate in the joint 72-hour soak with 1,000 deterministic runs and zero unexplained failures.

**P2** Add healing review and approval history, operator tooling and new domain certification. Require the same cancellation, isolation and replay tests before allowing each new domain on protected workers.
