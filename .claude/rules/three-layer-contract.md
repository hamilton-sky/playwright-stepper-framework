---
description: Three-layer contract — dependency direction, what belongs where, anti-patterns
globs:
  - "poms/**/*.py"
  - "stepper/sites/**/*.py"
  - "stepper/sites/**/*.json"
---

## Three-Layer Contract

```
  Layer   Location                      Responsibility
  ──────  ────────────────────────────  ──────────────────────────────────────────
  POM     poms/*/pages/                 Selectors + raw page interactions only.
                                        No flow logic. No credentials.
                                        All interactive locators are Locator objects.

  Glue    stepper/sites/*/pages/        Wraps POM into a named Stepper behavior.
                                        One action, one job.
                                        Always injects page=page, resolver=resolver.

  Flow    stepper/sites/*/workflows/    Controls order, conditions, variables.
          *.json                        No selectors. No imperative logic.
```

**Dependency direction: Flow → Glue → POM. Never reversed.**

### Belongs in POM
- Locator definitions (`Locator` value objects — see pom-layer.md)
- Low-level page interaction methods (fill, click, wait, read text)
- Page navigation (`open()`, `goto()`)
- State reads (`get_book_count()`, `is_logged_in()`)

### Belongs in Glue
- Mapping a workflow step to one or more POM calls
- Reading step params from `step.params`
- Storing results into `context`
- Short conditional logic specific to one action

### Belongs in Flow (JSON)
- Sequence of steps
- Conditional execution (`when:` clauses)
- Variable interpolation (`${context.var}`)
- Retry / loop constructs (`forEach:`)
- Parallel execution blocks

### Anti-patterns — never do these

| Anti-pattern | Why wrong |
|---|---|
| POM imports from `stepper/sites/` | Reverses dependency direction |
| Glue calls `page.locator()` directly with CSS strings | Bypasses resolver cascade |
| Flow JSON contains CSS selectors | Mixes selector concerns into flow |
| Glue constructs POM without `resolver=resolver` | Disables the entire cascade |
| Glue overrides `execute()` instead of `_execute()` | Skips pre/post hooks and context defaulting |
| POM contains `for book in books:` multi-page loop | Flow logic in wrong layer |
| Credentials hardcoded in POM or Glue | Should come from config/env |

### Enforced by the build

`stepper/tests/unit/test_layer_contract.py` fails CI on three of the anti-patterns
above, read straight off the source: a POM importing from `stepper`, a glue file
calling `.locator()` / `.get_by_*()` / `.query_selector*()` itself, and a workflow
passing `css` / `xpath` / `selector(s)` to a **site** action. Engine-level actions
(`click`, `assert_visible`, …) may still take an element cfg from the flow — the
heal-test workflows depend on it. `/verify-layers` remains the wider audit.

`validate` enforces the flow half for any workflow, not just shipped ones: a
site action's step carrying an `element`, or `css` / `xpath` / `selector(s)` /
`locator` in its `extra`, is a validation error (`element_not_accepted`,
`selector_in_flow`).
