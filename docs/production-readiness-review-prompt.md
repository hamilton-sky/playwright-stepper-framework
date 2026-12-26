# Prompt — Stepper Production Readiness Architecture Review

Act as a **principal software architect, senior distributed systems engineer, and adversarial technical reviewer**.

I want an independent assessment of the Stepper production readiness plan before implementation begins.

## 1. Repository and context

- [Stepper repository](https://github.com/hamilton-sky/playwright-stepper-framework)
- Branch `main`
- [Implementation plan](https://github.com/hamilton-sky/playwright-stepper-framework/blob/main/docs/production-readiness.md)
- [Plan commit `1dc0290`](https://github.com/hamilton-sky/playwright-stepper-framework/commit/1dc0290)

Stepper is a Python-based, declarative automation framework supporting browser automation, HTTP, databases, custom domains, self-healing, workflow execution, reporting and MCP integration.

Jobatarium is an independently maintained external integration. Stepper must remain independently deployable, testable and releasable.

## 2. Your objective

Review the proposed implementation plan against the **actual current codebase**.

Challenge its assumptions, priorities, technical decisions, dependencies and completeness.

Do not assume the existing plan is correct. Identify where it is overengineered, underengineered, redundant or solving the wrong problem.

**Do not implement any changes yet. This is a review and planning exercise only.**

## 3. Required investigation

Before making recommendations, complete the following investigation.

- Fetch and inspect the latest `main` branch.
- Follow repository instructions in `AGENTS.md`.
- Read the architecture documentation and production readiness plan.
- Trace actual execution paths through the CLI, MCP server, agent API, workflow runner, domain sessions, healing pipeline and reporting system.
- Inspect existing tests, CI workflows, packaging and release mechanisms.
- Run relevant existing tests where practical.
- Document the exact commit reviewed.

Distinguish between functionality that already exists, functionality that partially exists and functionality that genuinely needs implementation.

Support findings with file paths, function names and line references.

## 4. Challenge each P0 priority

### S1 — Execution contract and outcome reporting

- Is a new versioned execution contract necessary?
- Can existing result models and reporting structures be extended?
- Are operation IDs, attempt IDs and execution receipts justified?
- Could the proposed design introduce unnecessary abstractions?
- How should backward compatibility be maintained?

### S2 — Cancellation, cleanup and duplicate execution prevention

- Trace the complete subprocess and browser lifecycle.
- Identify cancellation gaps, orphaned processes and timeout behavior.
- Examine interactions between retries, healing and external side effects.
- Determine which idempotency guarantees Stepper can realistically provide.
- Identify responsibilities that belong to external callers or downstream systems.

### S3 — Execution isolation and permissions

- Review credential handling, workflow validation and domain restrictions.
- Assess separation between trusted local workflows and externally submitted workflows.
- Evaluate artifact isolation, report redaction and resource cleanup.
- Determine which protections belong inside Stepper and which belong to the deployment environment.
- Challenge the complexity of the proposed execution profiles.

### S4 — Packaging and reproducible deployments

- Evaluate existing packaging, installation and release workflows.
- Identify gaps between source installations and published wheels.
- Review dependency management and browser compatibility.
- Determine whether additional compatibility mechanisms are justified.
- Assess clean installation and rollback requirements.

### S5 — Standalone production readiness test suite

- Evaluate the existing test suite's effectiveness.
- Review all nine proposed acceptance scenarios.
- Identify missing failure scenarios and redundant tests.
- Assess whether the proposed release gates are realistic and measurable.
- Recommend appropriate unit, integration, end-to-end and resilience tests.

## 5. Independently identify missing priorities

Investigate whether any of the following deserve promotion to P0.

- Workflow schema validation and migration.
- Configuration management.
- Error classification and recovery.
- Structured logging and observability.
- Resource exhaustion and memory management.
- Concurrency and shared-state isolation.
- Self-healing correctness and false positives.
- Workflow determinism and reproducibility.
- Artifact retention and disk management.
- Public API stability.
- Plugin and custom-domain lifecycle.
- Cross-platform compatibility.
- Long-running execution reliability.
- Dependency and supply-chain management.

Do not automatically promote these items. Justify each recommendation using evidence from the repository.

## 6. Architectural constraints

Preserve these principles unless you can demonstrate a compelling reason to change them.

- Stepper remains an independent automation engine.
- Jobatarium remains an optional external integration.
- No dependency on a particular queue, cloud provider or orchestration platform.
- Preserve the existing three-layer architecture.
- Keep the engine domain-independent.
- Maintain deterministic execution wherever possible.
- Preserve existing CLI and MCP compatibility.
- Prefer incremental improvements over large rewrites.
- Avoid speculative abstractions.

## 7. Required deliverables

Produce a detailed review containing the following sections.

### A. Executive assessment

- Current production readiness.
- Strengths and weaknesses.
- Biggest architectural risks.
- Whether implementation should proceed as planned.

### B. Codebase evidence matrix

| Plan item | Existing implementation | Actual gap | Evidence | Recommendation |
|---|---|---|---|---|

### C. P0 priority verdict

Assign each proposed priority one verdict and explain each decision.

- **KEEP**
- **MODIFY**
- **SPLIT**
- **DEFER**
- **REMOVE**

### D. Risk register

| Risk | Likelihood | Impact | Existing mitigation | Recommended mitigation | Priority |
|---|---|---|---|---|---|

### E. Missing requirements

Identify production-critical requirements overlooked by the original plan.

### F. Overengineering assessment

Identify unnecessary complexity, premature abstractions and opportunities to reuse existing functionality.

### G. Revised implementation roadmap

Provide your recommended implementation sequence, including the following details.

- Dependencies.
- Specific files and modules affected.
- Estimated engineering effort.
- Acceptance criteria.
- Regression risks.
- Backward compatibility requirements.
- Rollback considerations.

Include a Mermaid dependency diagram.

### H. Production release criteria

Define measurable criteria that Stepper must satisfy before being considered production-ready for unattended automation.

### I. Final recommendation

Answer these questions explicitly.

1. What should we implement first?
2. What should we remove from the current plan?
3. What are we currently underestimating?
4. What are we overcomplicating?
5. What could cause Stepper to fail in production despite passing its existing tests?
6. What is the smallest credible production-ready release?
7. Which architectural decisions would be expensive to reverse later?

## 8. Review standards

- Be critical and independent.
- Challenge the original author's conclusions.
- Separate confirmed defects from hypothetical risks.
- Separate observations from recommendations.
- Cite actual code and check documentation against the implementation.
- Explain trade-offs and alternative approaches.
- Avoid generic enterprise best practices without demonstrating relevance.
- Prioritize correctness, maintainability and operational reliability over feature expansion.
- Clearly identify anything you could not verify.

**Do not modify source code, create implementation branches, commit changes or push anything. Return the complete review for discussion and approval before implementation.**
