---
name: new-action
description: Add a new glue action to an existing site, wired correctly with resolver injection.
argument-hint: "<site-name> <action-name> [<pom-page>]"
---

Add a new glue action to an existing site.

## Parse $ARGUMENTS

- `<site-name>` — e.g. `openlibrary`, `saucedemo`
- `<action-name>` — e.g. `ol_remove_book`, `sd_apply_filter`
- `<pom-page>` — optional, the POM class to use (e.g. `BookDetailPage`)

If arguments are missing, ask before proceeding.

## Pre-flight

0. Find where the site lives ([.claude/rules/where-a-site-goes.md](../../rules/where-a-site-goes.md)): a user's site is
   `<project>/sites/<site-name>/` (glue in `pages/`, POMs in `poms/`, relative
   imports: `from ..poms.<page> import ...`, `from ..config import load_settings`);
   a shipped demo site is `stepper/sites/<site-name>/` + `poms/<site-name>/`.
   `python -m stepper list` shows which. Write the new file beside the site's
   other glue, never into a shipped site for a user's app.
1. Verify the site's `pages/` folder exists (paths below are the in-repo
   layout; in a project use the step 0 equivalents).
2. Verify the referenced POM exists (`poms/<site>/pages/`, or the project site's `poms/`).
3. Check `stepper/engine/actions/factory.py` to understand how registration works.

## What to create

Create `stepper/sites/<site-name>/pages/<action_name>_action.py`:

```python
from stepper.engine.browser.human_behaviour import HumanBehaviour
from stepper.engine.interfaces import StepConfig, StepResult, ExecutionContext
from stepper.engine.glue.base_page_module import PageModule
from stepper.engine.glue.glue_action import GlueAction
from stepper.engine.params import Param


class <PageModuleClass>(PageModule):
    action_prefix = "<site-prefix>"                 # every action_name starts with "<site-prefix>_"

    class <ActionClass>(GlueAction):
        action_name = "<site-prefix>_<action-name>"
        read_only   = False                         # True → safe inside ParallelAction
        # Every key _execute reads from step.extra, typed. `()` if none.
        # test_action_params_declared.py fails if this and _execute disagree.
        params      = (Param("<key>", "text", required=True, doc="<what it is>"),)

        async def _execute(self, page, step: StepConfig, resolver,
                           context: ExecutionContext,
                           behaviour: HumanBehaviour | None = None) -> StepResult:
            # Import POMs lazily so the glue module has no top-level poms dependency.
            from poms.<site>.config import load_settings
            from poms.<site>.pages.<pom_module> import <PomClass>

            settings = load_settings()
            driver   = self._driver(page)
            pom      = self._build_pom(
                <PomClass>, driver, settings.base_url, settings.delays,
                page=page, resolver=resolver, behaviour=behaviour,   # ← enforced by _build_pom
            )
            if not await pom.<method>():
                return StepResult(step=step, status="failed",
                                  error="<site-prefix>_<action-name>: <method>() did not act")
            return StepResult(step=step, status="passed")

    @classmethod
    def register(cls, registry) -> None:
        cls.register_actions(registry, cls.<ActionClass>())
```

## After creating

1. Register the action: confirm the PageModule's `register()` is reached from
   `stepper/sites/<site>/register.py`, which startup finds and calls once
   (`stepper/bootstrap/discovery.py`).
2. Add a usage example step to the relevant workflow JSON.
3. Remind: run `/verify-layers` to confirm the new action doesn't violate the three-layer contract.
