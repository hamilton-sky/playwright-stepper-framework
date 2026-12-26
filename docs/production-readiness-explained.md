# How production readiness improves Stepper

[Implementation plan](production-readiness.md) · [Independent review](production-readiness-review.md) · [Review prompt](production-readiness-review-prompt.md)

The goal is to let Stepper run unattended and give a trustworthy answer to three questions. Did the workflow finish? Did it achieve the intended result? Did it release everything it opened?

This guide illustrates the plan at [3defe85](https://github.com/hamilton-sky/playwright-stepper-framework/commit/3defe85). The diagrams simplify the implementation. The first protected release targets one approved read-only workflow on one contained host. Write recovery, additional domains and protected healing have separate acceptance criteria.

## 1. The big picture

### Stepper today

Stepper already supports declarative workflows, AI-assisted healing, multiple domains, reporting and MCP integration. This simplified view follows one step through the engine. Retries and healing depend on configuration.

```mermaid
flowchart TD
    A[User or AI agent] --> B[CLI, MCP or UI]
    B --> C[JSON workflow]
    C --> D[Stepper engine]
    D --> E[Browser]
    D --> F[Database]
    D --> G[HTTP API]
    D --> H[Desktop]
    E & F & G & H --> I[Execution results]
    I --> J{Step succeeded?}
    J -->|No, recovery enabled| K[Retry or self-healing]
    K --> D
    J -->|Yes or recovery exhausted| L[Report]
    style D fill:#2563eb,color:#fff
    style K fill:#b45309,color:#fff
```

The review found gaps when a workflow stops midway, a session fails to open or a report contains only part of the evidence. An external caller also needs to know whether repeating an action could duplicate a real-world effect.

### Proposed protected execution after P0

```mermaid
flowchart TD
    A[User or AI agent] --> B[CLI or MCP]
    B --> C{Execution policy}
    C -->|Rejected| X[Safe refusal]
    C -->|Approved| D[Execution attempt]
    D --> E[Supervised execution]
    subgraph Engine[Stepper engine]
        E --> F[Workflow runner]
        F --> G[Browser]
        F --> H[Database]
        F --> I[HTTP API]
    end
    E --> J[Cancellation and cleanup]
    F --> K[Execution evidence]
    K --> L{Verify results}
    L -->|Complete| M[Verified outcome]
    L -->|Incomplete| N[Interrupted or uncertain]
    J --> O[Resource cleanup]
    O --> P[Recoverable report]
    M & N --> P
    style C fill:#7c3aed,color:#fff
    style D fill:#7c3aed,color:#fff
    style E fill:#2563eb,color:#fff
    style J fill:#7c3aed,color:#fff
    style L fill:#7c3aed,color:#fff
    style M fill:#15803d,color:#fff
    style N fill:#b45309,color:#fff
    style X fill:#b91c1c,color:#fff
```

Purple highlights new checks and controls around the existing engine. The domains illustrate possible destinations. A deployment only enables the actions approved for its workflow.

## 2. Stage A — Catch regressions before release

**Estimate of 2–3 engineering days.** Stage A turns the review findings into reproducible tests. Stage B fixes the reporting behavior.

Imagine a workflow that fetches an invoice.

| Step | Action | Available evidence |
|---|---|---|
| 1 | Open website | Passed |
| 2 | Log in | Passed |
| 3 | Download invoice | Missing |
| 4 | Verify invoice | Missing |

The reviewer demonstrated the same problem with a synthetic two-step summary and one passing row. The available rows contained no recorded failure, so the status calculation returned `passed`.

### Current reporting gap

```mermaid
flowchart LR
    A[4 expected steps] --> B[2 recorded steps]
    B --> C{Any recorded failures?}
    C -->|No| D[Incorrect pass]
    style B fill:#b45309,color:#fff
    style D fill:#b91c1c,color:#fff
```

### Proposed evidence check

```mermaid
flowchart TD
    A[4 expected steps] --> B[2 recorded steps]
    B --> C{Evidence complete?}
    C -->|No| D[Interrupted]
    C -->|Yes| E{Any failures?}
    E -->|Yes| F[Failed]
    E -->|No| G[Passed]
    style D fill:#b45309,color:#fff
    style F fill:#b91c1c,color:#fff
    style G fill:#15803d,color:#fff
```

Completeness depends on the reporter's rules for branches, deliberate skips, nested steps and required assertions. Counting the lines in the original JSON would miss those distinctions.

Stage A also reproduces four failing archive lookup cases from the review. A run must never receive a neighboring run's report. The tests should distinguish a filesystem fixture issue from an actual attribution defect.

## 3. Stage B — Make every execution trustworthy

**Estimate of 4–7 engineering days.** A failed assertion, a refused request and a process that disappeared require different responses.

### Execution lifecycle

```mermaid
stateDiagram-v2
    [*] --> Pending
    Pending --> Validating
    Validating --> Rejected: Invalid workflow
    Validating --> Running: Approved
    Running --> Verifying: Execution finished
    Running --> Interrupted: Crash or timeout
    Running --> Cancelled: Stop requested
    Verifying --> Passed: Complete and successful
    Verifying --> Failed: Assertion failed
    Verifying --> Interrupted: Missing evidence
    Passed --> [*]
    Failed --> [*]
    Rejected --> [*]
    Interrupted --> [*]
    Cancelled --> [*]
```

This diagram combines the states for readability. The proposed report keeps lifecycle, workflow verdict, evidence availability and cleanup separate. For example, a fully executed assertion failure is a finished run with a failed verdict. Losing an optional screenshot can degrade the evidence while leaving that verdict intact.

### Lost connection today

An AI agent requests an inventory check. If the response disappears and the client lacks a reliable lookup key, it may repeat work unnecessarily.

```mermaid
sequenceDiagram
    participant AI as AI agent
    participant S as Stepper
    participant B as Browser
    AI->>S: Run inventory workflow
    S->>B: Execute workflow
    B-->>S: Completed successfully
    S--xAI: Connection lost
    Note over AI: Did it finish?
    AI->>S: Run workflow again
    S->>B: Execute again
```

### Recovery with a known reference

```mermaid
sequenceDiagram
    participant AI as AI agent
    participant S as Stepper
    participant R as Execution records
    participant B as Browser
    AI->>S: Run workflow with reference ABC
    S->>R: Save pending attempt
    S->>B: Execute workflow
    B-->>S: Completed successfully
    S->>R: Save verified result
    S--xAI: Connection lost
    AI->>S: Retrieve result ABC
    S->>R: Find execution record
    R-->>S: Verified result
    S-->>AI: Workflow completed
```

The authorized caller knows the reference before dispatch. If the final response disappears, the caller can retrieve the saved result. If Stepper crashed before finalization, lookup should surface an unresolved attempt and preserve the available evidence.

### Illustrative future reports

These examples show the intended distinctions. Field names and version numbers are illustrative.

```json
{
  "attempt_id": "attempt_1024",
  "workflow": "check_inventory",
  "engine_version": "0.4.0",
  "lifecycle": "finished",
  "verdict": "passed",
  "evidence": "complete",
  "cleanup": "successful",
  "steps": {"expected": 5, "passed": 5, "failed": 0, "skipped": 0}
}
```

An interrupted run might return the following record.

```json
{
  "attempt_id": "attempt_1025",
  "workflow": "check_inventory",
  "lifecycle": "interrupted",
  "verdict": "unknown",
  "evidence": "incomplete",
  "cleanup": "successful",
  "reason": "browser_disconnected"
}
```

## 4. Stage C — Prevent resource leaks and orphaned processes

**Estimate of 5–9 engineering days.** A machine running 100 workflows each day can gradually lose available memory or CPU capacity if failed attempts leave browser processes behind.

### A failure during setup

```mermaid
flowchart TD
    A[Stepper starts] --> B[Start Playwright]
    B --> C[Launch Chromium]
    C --> D[Create browser context]
    D --> E[Create page]
    E --> F[Register session]
    F --> G[Execute workflow]
    G --> H[Close session]
    D -->|Initialization fails| I[Exception]
    I --> J[Session may never be registered]
    J --> K[Potential resource leak]
    style I fill:#b91c1c,color:#fff
    style J fill:#b45309,color:#fff
    style K fill:#b91c1c,color:#fff
```

A fake adapter confirmed the cleanup gap during initialization. A live browser leak still needs verification.

### Cleanup as resources are acquired

```mermaid
flowchart TD
    A[Start Playwright] --> B[Register cleanup]
    B --> C[Launch browser]
    C --> D[Register cleanup]
    D --> E[Create context]
    E --> F[Register cleanup]
    F --> G[Create and track page]
    G --> H[Execute workflow]
    C & E & G & H -->|Failure or completion| I[Cleanup acquired resources]
    I --> J[Close owned page]
    J --> K[Close owned context]
    K --> L[Close owned browser]
    L --> M[Stop Playwright]
    style I fill:#2563eb,color:#fff
    style M fill:#15803d,color:#fff
```

Stepper releases acquired resources in reverse order, skips anything it never opened and preserves the original error if cleanup also fails.

### Why cancellation must reach more than one process

```mermaid
flowchart TD
    A[AI agent or MCP client] --> B[Stepper MCP server]
    B --> C[Python workflow process]
    C --> D[Playwright driver]
    D --> E[Chromium]
    E --> F[Renderer process]
    E --> G[Network process]
    E --> H[Other browser processes]
    style B fill:#2563eb,color:#fff
    style C fill:#2563eb,color:#fff
```

Closing the MCP connection alone can leave child processes running. Stage C makes ownership explicit.

### Proposed cancellation sequence

```mermaid
flowchart TD
    A[Cancellation requested] --> B[Stop new steps]
    B --> C[Cancel pending actions]
    C --> D[Close owned sessions]
    D --> E{Processes stopped?}
    E -->|Yes| F[Record cancellation]
    E -->|No| G[Grace period]
    G --> H[Terminate remaining owned processes]
    H --> I[Verify cleanup]
    I -->|Clean| F
    I -->|Survivors| J[Record failure and block reuse]
    style A fill:#b45309,color:#fff
    style H fill:#b91c1c,color:#fff
    style F fill:#15803d,color:#fff
```

An independent host supervisor must handle abrupt parent death. Cancellation tests also check that unrelated processes survive and that no delayed request arrives after shutdown.

## 5. Stage D — Give AI agents a controlled execution mode

**Estimate of 5–8 engineering days.** An agent that can generate a workflow may ask for actions beyond the operator's intended scope. In protected mode, the operator selects a fixed workflow and allowed inputs before Stepper loads project code.

```mermaid
flowchart TD
    A[AI agent] --> B[Stepper MCP]
    B --> C[Execution policy]
    C --> D{Approved workflow?}
    D -->|No| X[Reject]
    D -->|Yes| E{Approved domain?}
    E -->|No| X
    E -->|Yes| F{Approved destination?}
    F -->|No| X
    F -->|Yes| G{Read-only actions?}
    G -->|No| X
    G -->|Yes| H[Execute workflow]
    H --> I[Filter sensitive evidence]
    I --> J[Return report]
    style C fill:#7c3aed,color:#fff
    style X fill:#b91c1c,color:#fff
    style H fill:#15803d,color:#fff
```

Suppose the approved workflow checks inventory.

| Requested action | Proposed protected behavior |
|---|---|
| Open the approved inventory page | Allow |
| Read product quantity | Allow |
| Verify availability | Allow |
| Navigate to an unknown website | Reject |
| Delete a product | Reject |
| Execute an arbitrary script | Reject |
| Override application credentials | Reject |
| Export unrestricted sensitive screenshots | Reject |

### Development and protected execution

| Capability | Local development | Initial protected mode |
|---|---|---|
| Dynamic JSON workflows | Available | Disabled |
| Approved named workflows | Available | One pinned workflow |
| Custom actions | Available | Only reviewed, pinned actions |
| Self-healing | Configurable | Disabled |
| Write operations | Supported by actions | Disabled |
| Destination restrictions | Configuration dependent | Enforced |
| Execution limits | Configurable | Required |
| Artifact filtering | Existing behavior | Enforced |

Local development retains flexibility for creating and testing workflows. Protected execution also requires host-level process isolation, network restrictions, credential management and quotas. Each attempt needs private browser state, reports and temporary files.

## 6. Stage E — Verify the package that operators install

**Estimate of 3–5 engineering days.** A worker can run a different Stepper version from the developer's checkout. Extend existing CI and clean-install tests so that the exact candidate wheel runs outside the source tree.

```mermaid
flowchart TD
    A[Developer or AI agent] --> B[GitHub]
    B --> C[Unit tests]
    C --> D[Integration tests]
    D --> E[Build Python wheel]
    E --> F[Install in clean environment]
    F --> G[CLI verification]
    F --> H[MCP verification]
    F --> I[Browser verification]
    G & H & I --> J[Production acceptance tests]
    J --> K{All required tests pass?}
    K -->|No| L[Block release]
    K -->|Yes| M[Publish verified package]
    M --> N[Canary deployment]
    style L fill:#b91c1c,color:#fff
    style M fill:#15803d,color:#fff
    style N fill:#2563eb,color:#fff
```

Record the wheel digest, interpreter, dependency versions, browser build, host configuration and profile revision. This makes the tested deployment reproducible and gives operators a known configuration to restore.

### Nine production acceptance scenarios

| ID | What we simulate | What Stepper must demonstrate |
|---|---|---|
| E01 | Multiple attempts and an inaccessible archive | Correct report ownership |
| E02 | MCP connection lost | No surviving managed execution or later request |
| E03 | Unauthorized write | Refusal before side effects |
| E04 | Cancellation, failed setup and crashes | Reliable cleanup without harming unrelated processes |
| E05 | Invalid workflow or changed definition | Refusal before execution |
| E06 | Failed or incomplete results | Accurate verdict |
| E07 | Lost response or damaged report | Recoverable evidence without re-execution |
| E08 | Concurrent isolated instances | No cross-instance data leakage |
| E09 | Fresh installation and rollback | Reproducible deployment |

### The 100-run canary

Run the same approved workflow 100 consecutive times before promoting the first protected deployment.

```mermaid
flowchart LR
    A[Candidate release] --> B[100 controlled runs]
    B --> C[100 expected outcomes]
    B --> D[0 orphan processes]
    B --> E[0 incorrect reports]
    B --> F[0 unexpected failures]
    B --> G[Bounded resource usage]
    C & D & E & F & G --> H[Production approval]
    style B fill:#2563eb,color:#fff
    style H fill:#15803d,color:#fff
```

These are proposed targets. Check for handle growth after warm-up and disk use above quota. On a failure, pause new protected runs, preserve evidence and restore the last verified configuration. Keep protected mode disabled if the prior package cannot safely resume it.

## 7. Stage F — Protect business transactions

**Deferred until the first protected release is reliable.** Imagine Stepper submits a purchase order. The application saves the order, but Stepper never receives confirmation.

### How a retry can create a duplicate

```mermaid
sequenceDiagram
    participant S as Stepper
    participant A as Application
    participant D as Database
    S->>A: Submit purchase order
    A->>D: Create order 1001
    D-->>A: Saved
    A--xS: Response lost
    Note over S: Action appears to have failed
    S->>A: Retry submission
    A->>D: Create order 1002
    Note over D: Two orders created
```

### Future protected write execution

```mermaid
sequenceDiagram
    participant S as Stepper
    participant A as Application
    participant D as Database
    S->>A: Submit order with operation ABC
    A->>D: Atomically save order and operation ABC
    D-->>A: Order 1001
    A--xS: Response lost
    S->>A: Retry operation ABC
    A->>D: Check existing operation ABC
    D-->>A: Order 1001 already exists
    A-->>S: Return existing order
    Note over D: Only one order created
```

This is **idempotency**. The destination must enforce uniqueness and record the operation and its effect atomically. Each intentional order needs its own identity. A retry of the same order needs the same identity.

Stepper cannot guarantee that an arbitrary browser click happens exactly once. If an action may have succeeded and the destination lacks a reliable recovery mechanism, Stepper should stop for reconciliation before another submission.

## 8. How this affects self-healing

The first protected release disables healing. A later policy could allow recovery where the outcome can be independently verified.

```mermaid
flowchart TD
    A[Element not found] --> B[Resolver cascade]
    B --> C{Resolved?}
    C -->|Yes| D[Perform action]
    C -->|No| E{Healing permitted?}
    E -->|No| F[Stop and report]
    E -->|Yes| G[Self-healing]
    G --> H{Confidence sufficient?}
    H -->|No| F
    H -->|Yes| I[Execute replacement]
    I --> J{Business outcome verified?}
    J -->|Yes| K[Verified heal]
    J -->|No| F
    style G fill:#7c3aed,color:#fff
    style K fill:#15803d,color:#fff
    style F fill:#b91c1c,color:#fff
```

If a website changes its button layout, locating a plausible replacement tells us little about what happened after the click. The workflow needs a separate check, such as verifying the expected item and quantity in the cart.

| Action | Possible future policy |
|---|---|
| Read a product title | Automatic healing |
| Find a search field | Automatic with verification |
| Navigate to a known page | Approved destinations only |
| Update a customer record | Explicit policy |
| Submit a payment | Certified transaction policy |
| Delete an account | Manual approval |

## 9. How Stepper fits into the broader ecosystem

Stepper remains independently deployable. Jobatarium is one possible external MCP client. The diagram shows the broader direction, including a possible future AWS domain. Each interface and domain requires separate protected-mode verification.

```mermaid
flowchart TD
    A[Codex] --> M[MCP interface]
    B[Claude] --> M
    C[Other AI agents] --> M
    D[Jobatarium] --> M
    E[GitHub Actions] --> N[CLI interface]
    F[Local scheduler] --> N
    G[Developer] --> U[Stepper UI]
    M & N & U --> S
    subgraph Stepper[Independent Stepper runtime]
        S[Execution controller]
        S --> P[Execution policy]
        P --> W[Workflow engine]
        W --> R[Resolver and healing]
        W --> T[Session management]
        W --> V[Verified reports]
    end
    T --> WEB[Browser]
    T --> DB[Database]
    T --> API[HTTP]
    T --> MAC[Desktop]
    T --> AWS[Future AWS domain]
    style S fill:#2563eb,color:#fff
    style W fill:#2563eb,color:#fff
    style P fill:#7c3aed,color:#fff
    style V fill:#15803d,color:#fff
    style D fill:#b45309,color:#fff
```

Clients can choose their own scheduling and delivery mechanisms. Stepper owns the local execution outcome, resource cleanup and evidence.

## 10. What changes for an operator

| Capability | Current situation | Target |
|---|---|---|
| Workflow execution | Functional engine | Verified completion |
| Error reporting | Incomplete evidence can look successful | Explicit outcome classification |
| Crash recovery | Limited evidence recovery | Recoverable execution records |
| Browser cleanup | Potential gaps during setup | Supervised resource management |
| Cancellation | Process cleanup needs verification | Verified termination of owned work |
| AI integration | Flexible MCP tools | Controlled execution options |
| Deployment | Existing package and CI | Verified installed release |
| Testing | Extensive unit coverage | Failure and recovery certification |
| Business transactions | Action-dependent retries | Later protected write execution |
| External integrations | Already supported | Independently testable contract |

## 11. Implementation sequence

```mermaid
flowchart TD
    A[Stage A<br/>Reproduce defects<br/>2–3 days]
    A --> B[Stage B<br/>Trustworthy execution<br/>4–7 days]
    A --> C[Stage C<br/>Resource lifecycle<br/>5–9 days]
    A --> D[Stage D<br/>Protected execution<br/>5–8 days]
    A --> E[Stage E<br/>Package test harness]
    B & C & D & E --> F[Production release gates<br/>3–5 days total for Stage E]
    F --> G[100-run canary]
    G --> H[First protected production release]
    H --> I[Stage F<br/>Protected writes]
    H --> J[Long-running reliability]
    H --> K[Additional certified domains]
    style A fill:#b45309,color:#fff
    style B fill:#2563eb,color:#fff
    style C fill:#2563eb,color:#fff
    style D fill:#2563eb,color:#fff
    style E fill:#2563eb,color:#fff
    style H fill:#15803d,color:#fff
```

Stages A–E total **19–32 engineering days** for one engineer familiar with the repository and one supported host. The branches show which work can start after the regression fixtures exist. Stage E's estimate includes both the harness and the final release checks.

## Why this matters

Stepper already combines a declarative workflow language, multiple domains, self-healing, MCP tools, an editor, scheduling and reports. The first milestone gives those features a shared standard for success.

An agent checking inventory should be able to tell the operator whether it verified the quantity, whether the run stopped before verification, and where to retrieve the evidence. When the answer is uncertain, Stepper should preserve that uncertainty so the caller can make a safe decision about what to do next.
