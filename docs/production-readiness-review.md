# Independent review of Stepper for unattended execution

## A. Executive assessment

**Proceed with a narrower first release.** Trusted local automation has useful validation, per-run reporting, browser ownership rules, and wheel smoke tests. I would withhold unattended approval until a single read-only flow can prove its outcome, stop reliably and keep evidence private. A write-capable release requires separate evidence of downstream recovery.

I reviewed fetched origin/main at **24dc1d92a3af0a9366ca08371ee733f462567d89**, detached. The plan file matches 1dc0290 despite its older baseline. I used AGENTS.md, the architecture sections on layers, lifecycle, healing and reports, the plan, runtime, tests and workflows. The graph was indexing, so I inspected source directly. Python 3.14 via pytest ran the two job modules with bytecode and pytest caching disabled. **22 passed in 78.66 seconds.** This independent pass excludes the full unit run handled separately. I did not run live browser cancellation, release publishing, platform containment, soak or rollback. No production incident or actual data exposure is inferred.

Three direct Python probes showed why green job tests are insufficient.

* With a summary declaring two steps and zero failures, one passed row yields **passed** from agent_api._status. The reader can fall back to progress when final results are unavailable. This is a helper-level demonstration of inconsistent evidence, not a measured crash rate.
* job_answer returned a normal response for ran=true, status=incomplete and exit_code=1. It did not turn this into a pass, but clients cannot infer completion from transport success.
* A fake adapter acquired a resource and raised in open. SessionSet.close_all never called its close. WebSession has multiple awaits after starting Playwright. A real orphan is possible but was not demonstrated.

## B. Codebase evidence matrix

Paths without a repository prefix below are under stepper/. The architecture diagram at ARCHITECTURE.md:292–317 describes plan-time and runtime substitution. Both phases matter to authorization.

| Plan item | Existing implementation | Actual gap | Evidence | Recommendation |
|---|---|---|---|---|
| S1 verdict | CLI cmd_run calls pipeline.run, _exit_code maps failed steps to 1. MCP job_run_flow uses an AnyIO worker thread and job_answer | Timeout and refusal become tool errors. A non-timeout partial run can return normally | cli.py:585,661–705, mcp_server.py:91–127 | Preserve legacy behavior and add an explicit protected result adapter |
| S1 terminal evidence | RunReportReporter records redacted progress and saves summary before results. _run_row derives counts from readable rows | There is a window with summary but missing results. _status does not reconcile expected counts | engine/reporter/run_report_reporter.py:201–273, engine/reporter/run_report_manager.py:127–147, agent_api.py:637–687 | Require complete validated results, consistent counts and expected exit before declaring finished |
| S1 correlation | _tag_child_run plus launch.json and _find_blocking_run reject preexisting IDs and require matching tag | A missing match produces a claim that nothing started even after launch. A report ID cannot cover preflight | agent_api.py:1184–1191,1297–1357, engine/reporter/run_report_reporter.py:118–143 | Persist an attempt before launch and distinguish never launched from unknown |
| S2 supervision | _run_flow_process clamps timeout to 5–3600s, collects both pipes and later slices 30 lines. start_run already creates a group | The blocking route lacks equivalent group ownership, bounded capture and explicit cancellation | agent_api.py:1236–1242,1329–1346 | Reuse argv and launch primitives, drain continuously and bound bytes |
| S2 sessions | pipeline.run prepares, builds sessions and enters _logged_run around build_pipeline and execute_pipeline. close_run releases the lock even on error | SessionSet records only successful opens. A later close exception can supersede an earlier failure despite the comment | bootstrap/pipeline.py:711–722,750–756,800–812,903–909, engine/session.py:159–184,209–234 | Unwind partial acquisitions in the owner, retain primary error and separately report cleanup |
| S2 web | WebSession starts Playwright, launches if owned, loads state, opens context/page, closes context then owned browser and driver. Electron disconnects | Cancellation during setup and shared storage demand explicit policy | domains/web/session.py:89–144,175–191,207–225, bootstrap/pipeline.py:786–797 | Exclude attachments and persistent login state initially |
| S2 effects | StepRunner retries, replays cache, injects scroll/wait and tries replacements. Assertions are optional. Driver-only POM fallback tries another candidate after an exception | A successful replay does not prove the first action had no effect | engine/runner/step_runner.py:354–407,437–498,541–585,601–636, repository poms/shared/base_page.py:143–161 | Reject effectful actions in the initial profile, audit adapter retries before admitting writes |
| S3 policy | run_flow validates inline data, discovers nested domains and checks allowlist. A named flow is read then launched by name | Resolution can change. Registration imports components before executing actions. Job mode still registers other tools | agent_api.py:240–254,1064–1105, engine/planner/domains.py:43–57, bootstrap/infra.py:44–68, mcp_server.py:237–243 | Isolate trusted registration before import, run only an approved immutable plan and expose minimal tools |
| S3 confidentiality | Job env overrides refused, redaction helpers and ZIP member symlink exclusion exist | _run_command inherits environment and puts variables in argv. read_run includes logs and paths. ZIP collects regular files broadly and separate PNG listing only checks is_file | mcp_server.py:102–107, agent_api.py:816–864,1111–1124,1135–1167, engine/reporter/redact.py:38–99 | Use minimal child environment, no secret argv, approved exports only, no links and byte limits |
| S4 delivery | Engine-only wheel excludes sites and tests. CI has clean install, Windows units and browser checks. Publication builds and smoke-tests db_smoke and UI | The release build needs actual stdio MCP coverage and a recorded dependency/browser pairing | repository pyproject.toml:25,46,71–85, requirements.txt:7, .github/workflows/ci.yml:39–82,121–124,389–410, .github/workflows/publish.yml:220–244 | Extend publish checks on the exact artifact. Keep test fixtures outside installed imports |
| S5 tests | Inline and named restrictions, bundling, tool errors, failed-step reports and private projects are covered | These checks do not establish durable terminal evidence or process containment | tests/unit/test_job_mode.py:39–175, tests/unit/test_job_report_isolation.py:23 | Preserve current checks and add fault injection across process boundaries |

## C. P0 priority verdict

* **S1 — MODIFY.** Version only the externally consumed envelope. Reuse step rows, report status and child tag. Keep attempt identity outside mutable workflow ExecutionContext. Generate a local attempt ID before validation and persist pending state before spawn. Give the launcher a way to know the lookup key before a lost reply, such as a caller-generated request reference bound to an authenticated local scope. A receipt returned only at completion cannot solve E07. Keep operation IDs optional for reads. Enforce atomic conflict detection only when accepting repeatable operations. Separate lifecycle, workflow verdict, evidence availability and cleanup. Expected CLI 1 with complete failed assertions is finished. Missing terminal evidence after spawn is interrupted. A missing optional screenshot after completion degrades evidence without rewriting history.
* **S2 — SPLIT.** Ship cleanup, cancellation and a deny-by-default read-only policy first. Cancellation needs an observable signal outside the waiting thread, cooperative checkpoints, a grace period and an independent host owner for abrupt parent death. The caller owns leases, retry timing and reconciliation. Stepper can stop local retries and preserve uncertainty. Only a downstream atomic key-and-effect transaction can demonstrate deduplication. No UI action is certified by this review.
* **S3 — MODIFY.** Start with one fixed deployment configuration. Refuse dynamic destinations, inline flows, runtime-generated actions, unknown hooks, arbitrary plugins, healing and unapproved nested constructs. Permit static expansion only when every definition is pinned. Enforce destination restrictions again at use. The built-in HTTP transport already declines redirects and caps response reads (engine/transport.py:74–115). Browser traffic still needs host egress controls. The host owns OS isolation, credentials, quotas and containment. A Python plugin shares process privileges.
* **S4 — KEEP.** Begin packaging tests immediately. Pin the tested deployment separately from broad library bounds. Record exact wheel hash, interpreter, dependencies, browser if applicable and profile revision. Exercise preflight in the installed interpreter. A schema only under excluded tests cannot serve as a runtime resource.
* **S5 — MODIFY.** Gate capabilities individually. Reuse local fixtures and test outputs. Run write recovery before enabling writes, with a mandatory refusal test in the read-only release.

## D. Risk register

Likelihood is a qualitative exposure estimate for unattended operation. The probes above establish behavior under injected conditions.

| Risk | Likelihood | Impact | Existing mitigation | Recommended mitigation | Priority |
|---|---|---|---|---|---|
| Inconsistent evidence appears green | Medium | High | Summary and progress | Commit validated terminal evidence last | P0 |
| Partial setup strands resources | Medium | High | Reverse-order close | Fault-test every acquisition and cleanup stage | P0 |
| Work survives disconnect | Medium | Critical | Child timeout | Independent containment and process census | P0 |
| Cross-run disclosure or state reuse | Medium | Critical | Tags, masking, lock | Private roots, scoped tools, export allowlist | P0 |
| Resource exhaustion by logs, artifacts or backlog | High over time | High | Timeout, HTTP body cap | Admission limits, byte quotas, rotation and reserved receipt space | P0 |
| Unintended repeated external effect | High if writes enabled | Critical | Optional heal assertions | Refuse writes until deduplication or manual recovery proven | P0 for writes |
| Wheel dependency drift | Medium | High | CI install smoke | Exact release artifact replay and rollback | P0 |
| False positive heal | Medium if enabled | High | Replacement checks | Disable by default, require business postconditions to enable | P0 for healing |

## E. Missing requirements

1. **P0 recovery and classification.** Persist pending before launch and finalize atomically after verifying child exit, report integrity and cleanup. On restart quarantine stale pending attempts until ownership is resolved. Record phase, stable error code, primary and cleanup failures, elapsed time and evidence state. A rename alone does not guarantee power-loss durability. Specify supported failure modes and test disk-full, concurrent claims and restart. Reserve capacity for terminal metadata. Refuse new work if the ledger is unavailable.
2. **P0 validation, configuration and determinism.** Bind approved resolved inputs, component versions and relevant nonsecret configuration to the same plan used for execution. Reject duplicate or unsupported definitions and any unresolved destination. Limit nesting, runtime steps and total wall time. Defer general schema migration, revision history and a configuration service. Existing planning and validation in bootstrap/pipeline.py:433–529 provide a starting point.
3. **P0 concurrency and retention.** Start with one active attempt per isolated worker and explicit busy refusal. Exercise concurrency across workers. Isolate state, logs, caches and downloads. Cap retained data and clean abandoned scratch without deleting active runs or unresolved receipts. Report scans in agent_api.py:1297–1332 grow with history. Test with a prepopulated directory. Retain deduplication evidence at least as long as the caller retry window.
4. **P0 API and deployment stability.** Test old clients, unknown contracts, trusted import boundaries and exact dependency provenance. Protect only platforms with passing host containment. Defer broad cross-platform certification, plugin lifecycle tooling and dependency infrastructure beyond reproducible deployment.
5. **P0 bounded reliability.** Record attempt-level events and run a short repeated-run leak check. Full tracing and the proposed 72-hour soak remain P1 for a bounded canary. Require a longer soak before advertising continuous high-volume service. Healing review history can wait while protected healing is disabled.

## F. Overengineering assessment

Avoid a second runner, a duplicate status hierarchy, a universal profile language, a generic per-action replay framework for the first read, and a queue-backed receipt service. Extend the current job adapter and local report manager. Reuse existing domain walking, validation, browser ownership and per-run tag checks. Keep policy in bootstrap and adapters, selectors in POMs, action composition in glue, and lifecycle logic domain-independent. A small local transactional index is justified once multiple clients can race on operation identity. It cannot deduplicate effects across machines.

## G. Revised roadmap

Estimates are engineering days for one engineer familiar with this repository and one supported host. They exclude external service changes.

| Stage and dependencies | Files | Effort | Acceptance and regression risk | Compatibility and rollback |
|---|---|---:|---|---|
| A. Freeze behavior and reproduce faults, independent | tests/unit/test_job_mode.py, test_job_report_isolation.py, engine/session.py tests | 2–3 | Reproduce three probes plus missing report, dual failure and argv/environment canary. Avoid brittle timing | Legacy fixtures remain green. Test-only rollback |
| B. Evidence boundary after A | agent_api.py, mcp_server.py, engine/reporter/run_report_reporter.py | 4–7 | Pending survives lost response. Count mismatch, corrupt row and unexpected exit never pass. Risk of confusing failed assertions with infrastructure errors | Opt-in v1. Disable new protected runs and retain readable records |
| C. Containment after A | agent_api.py, bootstrap/pipeline.py, engine/session.py, domains/web/session.py, engine/runner/step_runner.py | 5–9 | Fail each acquisition and kill during waits. Verify no owned survivors and preserve borrowed resources. Risk of killing unrelated work | Share launch primitives only. Disable unsupported hosts |
| D. Fixed read-only policy after A, integrate with B and C | bootstrap/infra.py, bootstrap/pipeline.py, agent_api.py, mcp_server.py, engine/reporter/redact.py | 5–8 | No unapproved imports, state reuse, captures or alternate destinations. Risk of changing local authoring | Separate startup mode. Fail closed if policy unavailable |
| E. Wheel harness after A, promote after B–D | pyproject.toml, repository .github/workflows/ci.yml and publish.yml, docs/releasing.md | 3–5 | Public stdio, clean install and old-wheel rehearsal. Risk of accidentally testing checkout | Keep legacy CLI defaults. Reinstall last verified pair or suspend service |
| F. Optional write capability after E | engine/actions/factory.py, engine/runner/step_runner.py, certified domain adapter and fixture | 7–12+ | Atomic key replay, changed-input rejection and ambiguous outcomes. Risk of unstable iteration identity | Disable writes independently. Reconcile outstanding effects before rollback |

~~~mermaid
flowchart LR
 A[Characterization] --> B[Evidence]
 A --> C[Containment]
 A --> D[Read only policy]
 A --> W[Wheel harness]
 W --> E[Canary gate]
 B --> E
 C --> E
 D --> E
 E --> F[Optional writes]
~~~

## H. Production release criteria

| Case | Gate and evidence |
|---|---|
| E01 | Unit-test distinct attempts and stable trusted lookup. For writes race two claims and reject conflicting inputs before opening a domain |
| E02 | Close real stdio during a blocked fixture. Observe zero surviving managed processes within a proposed five-second grace, no later request through the delayed probe deadline and recoverable uncertainty |
| E03 | Prove writes refused in the first release. Before enabling writes, drop the post-commit reply, retry locally and externally, count exactly one effect per logical occurrence and two for two intended iterations. Manual variant stops |
| E04 | Reuse E02 harness for navigation, sleep, setup, reporting and abrupt parent death. Unrelated process stays alive. No cleanup failure replaces primary diagnosis |
| E05 | Unit and installed checks for invalid schema, forbidden nested action, changed definitions or destination, untrusted registration and unsupported major. Zero session opens |
| E06 | Compare CLI 1 and finished failed assertions, CLI 0 and verified heals in legacy mode, plus protected healing refusal. Reject inconsistent terminal rows and missing required assertions |
| E07 | Disconnect after finalization and retrieve using the preknown reference without executing again. Remove a capture, truncate results, exhaust disk and restart with pending state. Distinguish each outcome |
| E08 | Run two isolated workers with identical names. Zero unauthorized reads or canaries in responses, errors, logs and extracted exports. Test oversize files, links and busy refusal |
| E09 | Install the exact candidate with MCP outside checkout, verify imports and public stdio, run legacy and unsupported clients, exercise missing required browser and reinstall the prior compatible wheel. If no predecessor supports receipts, preserve a standalone reader and keep protected mode disabled |

Run required unit, integration and installed gates with zero unexplained failures or skips per advertised platform. Proposed canary threshold is 100 consecutive deterministic read-only runs with zero residual children, zero unexpected outcomes, no open-handle growth after warm-up and disk usage below configured quota. Record platform, versions, commit, digests and sanitized evidence. Block promotion on unbounded output or missing evidence. On failure stop admission, drain owned work, preserve records and replay only the safe canary after rollback. Jobatarium and external credentials are unnecessary.

## I. Final recommendation

1. **First** reproduce incomplete evidence and partial-open cleanup failures, then implement durable attempt state and ownership in parallel.
2. **Remove from the initial gate** generalized write replay, unrestricted profile composition and all-platform certification. Keep refusal coverage.
3. **Underestimated** trust before plugin import, lost-reply discovery, partial acquisition, disk failure and adapter-level retries.
4. **Overcomplicated** a new shared execution model and broad compatibility machinery when a versioned boundary adapter and installed fixtures suffice.
5. **Failure despite passing tests** can follow a truncated report, parent death, failed startup, a secret-bearing artifact, or a second submission after an ambiguous click.
6. **Smallest credible release** is one pinned wheel and profile on one contained host, one operator-approved read-only fixture-backed flow, one active attempt per worker, bounded evidence and verified recovery through CLI and MCP.
7. **Expensive to reverse** are operation scope and canonicalization, retention and receipt semantics, public outcome meanings, plugin trust boundaries and promises of downstream deduplication. Document these before clients depend on them.

## Supplement from the coordinating agent

On the same commit, the full macOS Python 3.14 unit run produced 3,545 passes, five skips and five failures. With the checkout on PYTHONPATH the malformed-guard subprocess test passed. Four lookup variants of test_blocking_run_skips_untraversable_archive still failed in the focused rerun (four failures, five passes). The synthetic archive fixture yielded the neighboring run ID or a run when none was expected. Investigate fixture and runtime behavior on supported Python versions before concluding that real reports are affected. Add these cases to the first S1 gate alongside incomplete evidence. The independent reviewer did not have this full-suite result when writing A–I.
