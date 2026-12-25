# Jobatarium production readiness plan

**Proposed for review · baseline `70875e0` · no runtime changes**

Read with the [Stepper plan](production-readiness.md). This document owns the proposed queue contract and joint test matrix. Stepper owns the Python implementation. J and S identifiers are work items, not existing tickets. Each item is intended as a separately testable change.

## First release boundary

Ship one managed worker per browser machine, concurrency one, with approved workflows and disposable test data first. Keep generic MCP handlers working. Promote a workflow that writes external state only after demonstrating its recovery policy. Exclude arbitrary submitted code, new domains and fleet scaling from P0.

**Start with J1 and S1.** Agree on fixtures before changing either transport. Then implement J2 and S2 together, J3 and S3 together, J4 and S4 together. Build J5 and S5 incrementally from the first fixture. Enable protected claims last.

## Why this order

[Claim and completion](https://github.com/zakaihamilton/jobatarium/blob/70875e0221f20663c1961e39977dca5abfb03f74/src/lib/jobs.ts) already use row locks, lease tokens, expiry checks and bounded retries. The organization and submission key have a [unique index](https://github.com/zakaihamilton/jobatarium/blob/70875e0221f20663c1961e39977dca5abfb03f74/src/db/schema.ts). These protect queue records. A browser can still submit a form after the server has reassigned its job. The [worker](https://github.com/zakaihamilton/jobatarium/blob/70875e0221f20663c1961e39977dca5abfb03f74/src/worker/runner.ts) logs heartbeat failures and currently treats an abort as cancellation. The [MCP adapter](https://github.com/zakaihamilton/jobatarium/blob/70875e0221f20663c1961e39977dca5abfb03f74/src/worker/handlers/index.ts) closes the transport on abort. A subprocess can outlive it. Also, a failed upload or lost completion response can follow a successful external write.

## J1 · P0 · Freeze the execution contract and replay policy

**Owner** Queue API and storage. **Depends on** agreement with S1. **Deliver first** a failing PostgreSQL regression test for expiry after dispatch.

1. Add versioned JSON schemas and paired examples under `contracts/stepper/v1/`. Update `openapi.json`, worker types and the submit, claim, heartbeat, complete and fail routes. Preserve the current result body under `structuredContent`. Use an opt-in handler such as `mcp.stepper.run_flow_v1` to avoid silently changing existing handlers.
2. Assign a stable operation ID at submission and a unique attempt ID at each claim using the existing job_attempts record. Bind each to organization, job and queue run. Never use the reusable attempt count as identity. Keep lease tokens inside the worker API client. The server chooses the workflow revision, capability profile and replay policy from an approved registry. Resolve an immutable revision before enqueueing.
3. Store a canonical request fingerprint alongside the existing submission key. Resolve concurrent inserts transactionally using the unique index. Same organization, key and request return the original job. Changed inputs under the same key return 409. Include handler, revision, inputs, target and artifact identities in the comparison. Keep secrets out of public fingerprints.
4. Add a forward migration under `src/db/migrations/` and mirror it in `src/db/schema.ts`. Persist contract version, operation ID, policy and revision on jobs, plus phase, outcome, reason and result receipt on attempts. Add nullable fields first. Keep legacy rows readable. Use a terminal failed job with a separate `needs_review` disposition to preserve queue counts. Block ordinary retry and restart for that disposition across UI, API and MCP.
5. Record a lease-checked dispatch marker before launching Stepper. If acknowledgement is lost, do not launch. Serialize dispatch, expiry, stop and completion against the same job lock. Apply one decision function to explicit failure and expired claims. Persist the decision and event atomically.

### Contract v1

| Field | Authority and rule |
|---|---|
| contract_version, organization_id, job_id, operation_id, attempt_id | Server assigned. Worker passes a trusted context separately from tool arguments. Reject mismatches. |
| workflow_revision, profile_id, policy_revision | Immutable approved manifest and policy references. Verify locally before launch. |
| replay_policy | `read_only`, `deduplicated` or `manual`. Unclassified writes default to manual. |
| phase | `claimed` → `dispatched` → `result_recorded` → `finalized`. Transitions are monotonic and attempt scoped. |
| engine_version, worker_version, run_id | Record actual builds. A preflight refusal can have a null run ID. |
| outcome, reason_code, report | Use the table below. Retain Stepper's original step statuses and report. Validate the envelope before accepting it. |

| Observation | Queue action |
|---|---|
| `finished` with passing or failing assertions | Complete the job once. Show the workflow verdict separately. |
| `rejected` for invalid input, policy or incompatible version | Fail permanently with a stable reason. No retry. |
| `interrupted` before dispatch | Retry transient failures within the existing budget and backoff. |
| `interrupted` or missing answer after dispatch | Replay only read-only or demonstrably deduplicated operations. Otherwise require review. |
| `cancelled` | Stop work, preserve evidence and suppress retry. Flag any uncertain write for reconciliation. |
| Result recorded, artifacts outstanding | Resume delivery only. Never dispatch the workflow again. |

For a protected write, deduplication requires downstream enforcement of a stable operation and logical step key. A queue key alone cannot guarantee exactly-once external effects. Manual reconciliation records actor, evidence and disposition. A confirmed new business operation receives a new ID. A recovery of the same operation preserves its ID.

**Exit test** Race two producers and two claimers against PostgreSQL. Observe one logical job, one valid owner, separate attempt history and no automatic replay of an uncertain manual write. Verify totals for both queue runs and organization views.

## J2 · P0 · Stop stale workers and separate delivery from execution

**Owner** Worker runtime and API. **Depends on** J1 and S2 for process cleanup.

- Return the actual granted lease duration on claim and heartbeat. Start a monotonic deadline from each successful request's send time, subtracting a configurable shutdown margin. Count network time. Reject impossible heartbeat, timeout and margin combinations at startup. Test a 60-second lease with 20-second beats and a 10-second margin.
- Arm an independent watchdog before downloading inputs. A 409 on renewal or revoked authorization stops work immediately. Network and 5xx errors may retry only inside the remaining budget. Late responses cannot revive an aborted attempt. Check the deadline again after machine sleep and before each phase.
- Distinguish operator stop, lease loss, shutdown and timeout. Propagate the reason to downloads, MCP, multipart upload, retry timers and teardown. On lease loss, suppress stale writes including cancellation. Verify server ownership on every mutation. Have the worker supervise the process group even if MCP stops responding.
- Record a small durable, redacted result receipt before uploading large files. Use attempt-scoped upload IDs, checksums and a bounded spool. Make completion idempotent for an identical receipt. On a lost response, read back authoritative state before taking further action. If the spool is gone, mark evidence missing and preserve the verdict. Never convert delivery failure into another business execution.
- On worker termination stop claiming, drain within budget, then abort remaining groups. Preserve the server's authority over expired work. Document how to pause a worker and inspect unresolved attempts.

**Exit test** Use a fake clock for renewal races and two real processes for the network partition. Prove the old owner cannot update progress, complete, attach output or keep its managed browser running. Test an abrupt worker kill separately from a graceful stop.

## J3 · P0 · Isolate jobs and constrain capabilities

**Owner** Worker configuration and artifact API. **Depends on** J1 and S3.

1. Extend [worker configuration](https://github.com/zakaihamilton/jobatarium/blob/70875e0221f20663c1961e39977dca5abfb03f74/src/worker/config.ts) with operator-controlled profiles mapping handler to tool, approved workflow revisions, executable, limits and allowed outputs. Validate at startup and at claim. Reject caller overrides, wildcard routing for protected jobs and capability mismatches. Keep pairing credentials separate from child environment.
2. Create a private attempt directory with separate input, scratch, reports and browser state. Pass only explicit environment entries. Mount approved code read-only where supported. Enforce host egress and process limits through the deployment environment. Fail closed when the required isolation is unavailable.
3. Verify tenant, attempt and lease on artifact operations. Bound file count, bytes and elapsed time. Reject links, path escapes and unexpected types. Recheck the opened file before upload. Redact before storing logs, events, result text and failure details. Keep signed URLs out of logs.
4. Clean up on success, failure and cancellation. On restart reap only owned, expired directories with no live attempt or pending receipt. Define retention for queued uploads and alert on abandoned files.

**Exit test** Run concurrent synthetic organizations using identical filenames and secret canaries. Assert no cross-read, secret exposure, surviving browser profile or deletion of unrelated files. Revoke access during execution and verify the next renewal stops it.

## J4 · P0 · Reproducible worker rollout

**Owner** Release engineering. **Depends on** S4 and J3.

- Add a versioned installation manifest and sanitized example configuration to this repository. Capture the Node and pnpm pins from `package.json`, frozen lockfile, worker commit, Python runtime, Stepper wheel digest, browser revision and supported contract range. Keep machine credentials outside source control.
- Provide a preflight command that verifies the manifest, disk, permissions and MCP capabilities using the configured executable. Advertise the protected handler only after a successful check. Surface incompatibility to the operator before claims.
- Exercise clean install and rollback on a second machine. Drain before swapping an immutable installation. Retain the previous known-good pair and additive database columns. Never route protected jobs to an older generic worker.

**Exit test** A clean machine runs a local smoke job from the manifest. A deliberately mismatched wheel causes zero protected claims. Rollback preserves receipts and pending reviews.

## J5 · P0 · Joint release gate

**Owner** Jobatarium CI owns the end-to-end harness. Stepper CI owns fixture compatibility and child cleanup. Pin the sibling revision and wheel digest. Use a disposable PostgreSQL database with real migrations, local test identity and object-store adapters, the actual API routes, two worker processes, MCP over stdio and a loopback page plus a durable write counter. No production credentials or live customer jobs.

| ID | Inject | Required evidence |
|---|---|---|
| E01 | Duplicate submissions and concurrent claims | Same request resolves once, changed request conflicts, one valid lease |
| E02 | Drop heartbeats after dispatch, then deliver a late success | Old worker stops, stale writes rejected, manual operation held |
| E03 | Kill worker immediately after downstream commit | Deduplicated counter remains one across attempts, manual variant requires review |
| E04 | Stop during download, browser action and upload | Correct terminal reason, no retry, no managed child left |
| E05 | Invalid flow, forbidden domain, incompatible build | No action starts, deterministic rejection or ineligible claim |
| E06 | Failing assertion and successful heal | Two completed jobs with distinct accurate workflow reports |
| E07 | Lose completion response and fail multipart delivery | One result receipt, one business execution, delivery recovery only |
| E08 | Cross-tenant artifact request and secret canaries | Access denied and no canary in retained output |
| E09 | Restart with old schema data and roll back binaries | Legacy jobs readable, protected jobs stay isolated |

Run J1 unit and database tests on each change. Add the matrix to [CI](https://github.com/zakaihamilton/jobatarium/blob/70875e0221f20663c1961e39977dca5abfb03f74/.github/workflows/ci.yml) alongside `pnpm typecheck`, `pnpm lint`, `pnpm test` and `pnpm build`. Preserve sanitized attempt events, process counts, counter values and artifact hashes on failure. Treat a skipped required scenario as an incomplete gate.

## Deployment and review

Apply additive migrations, deploy the API with protected claims disabled, register a canary worker and run E01–E09. Enable one read-only workflow first. Enable writes one revision at a time after counter and reconciliation tests pass. Stop promotion on stale mutations, duplicate writes, leaked data or unexplained children. Pause claims, drain, retain evidence and revert to the last compatible pair. Review unresolved operations before resuming.

**Reviewer decisions** Confirm the dispatch boundary, who can clear a review hold, how long to retain receipts, and which target systems enforce deduplication. Challenge every path from failure to automatic retry, including UI restart and expiry.

**P1 after P0** Add a job-to-attempt timeline with separate verdicts, managed service startup and drain, alerts for lease loss and pending reviews, and a 72-hour soak including 1,000 deterministic runs. Require zero unexplained failures or orphaned processes before increasing concurrency.

**P2** Introduce capability-based pools, capacity planning and staged worker upgrades after measuring throughput, queue wait and recovery time. Keep concurrency one for browser workers until isolation is demonstrated under load.
