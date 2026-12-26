# Stepper Production Readiness — Stage A Implementation

You are the lead implementation engineer for [Stepper Framework](https://github.com/hamilton-sky/playwright-stepper-framework).

Before implementing anything, fetch the latest `main` branch and read the following documents in order.

1. [AGENTS.md](../AGENTS.md)
2. [ARCHITECTURE.md](../ARCHITECTURE.md)
3. [docs/production-readiness-explained.md](production-readiness-explained.md)
4. [docs/production-readiness-review.md](production-readiness-review.md)
5. [docs/production-readiness.md](production-readiness.md)

The production readiness plan is the implementation source of truth.

## Your assignment

Implement **Stage A — Reproduce confirmed defects and establish regression tests**.

Investigate the following findings.

- Incomplete execution evidence incorrectly reporting success.
- Incomplete MCP job reports being accepted as normal responses.
- Session initialization failures bypassing resource cleanup.
- Four failing run attribution tests involving inaccessible archives.
- Subprocess package discovery and installation behavior.

## Implementation requirements

- Follow existing repository architecture and coding conventions.
- Use codebase-memory-mcp for code discovery where available.
- Establish a baseline by running the existing unit tests.
- Reproduce each confirmed defect independently.
- Create deterministic regression tests.
- Distinguish implementation defects from test fixture and environment issues.
- Preserve existing public API compatibility.
- Keep Stepper independent of Jobatarium.
- Avoid unrelated refactoring.
- Do not introduce new architectural abstractions unless necessary.
- Do not implement Stages B–F.

## Git workflow

- Create a branch named `feature/production-readiness-stage-a` from the latest `main`.
- Make focused, logical commits.
- Push the branch and create a pull request against `main`.
- Do not merge the pull request.
- Do not conceal failing tests using skips or relaxed assertions.
- Clearly document any intentionally failing regression tests that require subsequent implementation.

## Required deliverables

Provide a final implementation report containing the following items.

1. Baseline test results.
2. Confirmed defects and root causes.
3. Files changed.
4. Regression tests added.
5. Remaining failures and their explanations.
6. Recommendations for Stage B.
7. Pull request URL.

**Stop after Stage A and wait for independent review.**
