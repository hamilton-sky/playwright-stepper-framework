"""
runner/hooks.py — Per-step hooks.

StepRunner's loop used to make two browser calls on every step, for every
domain: a CAPTCHA probe before the action and an auto-screenshot after it.
Both are web concerns, both ran unconditionally, and both swallowed their
exceptions — so a non-browser session did not crash on them, it silently
no-opped. That is incidental fault tolerance, not a seam.

The runner calls whatever hooks it was given and knows nothing about what
they do; the web domain supplies its two (stepper/domains/web/hooks.py) and a
domain with no browser supplies none. StepHook, the base, stays here.

See docs/universal-runner-plan.md — L1, L2, ticket T1.

Writing one
-----------
Subclass StepHook and override the half you need; both default to no-ops.

    class AuditHook(StepHook):
        async def after(self, session, step, result, idx):
            audit_log.write(step.action, result.status)

`before` may abort the step: return a StepResult and the action never runs,
that result is recorded, and the runner reports it like any other. Return
None to proceed. `after` sees the final result — after retries and after
healing — and may mutate it, which is how ScreenshotHook attaches a path.

Hooks are expected to swallow their own failures. A screenshot that cannot be
written must not fail the step it was documenting.
"""

from __future__ import annotations

import logging

from stepper.engine.interfaces import StepConfig, StepResult

logger = logging.getLogger(__name__)


class StepHook:
    """
    Base class for per-step hooks. Both methods are no-ops — override one.

    `idx` is the zero-based index of the step within the run, which is what
    the screenshot filenames are numbered from.
    """

    async def before(self, session, step: StepConfig, idx: int) -> StepResult | None:
        """Return a StepResult to abort the step; None to let it run."""
        return None

    async def after(self, session, step: StepConfig, result: StepResult, idx: int) -> None:
        """Observe or amend the finished result. Return value is ignored."""
        return None


# CaptchaHook, ScreenshotHook and default_web_hooks are the web domain's hooks
# and live in stepper/domains/web/hooks.py. Resolved lazily for one release, so
# this module does not import a domain at load time.
_MOVED_TO_WEB = {"CaptchaHook", "ScreenshotHook", "default_web_hooks"}


def __getattr__(name):
    if name in _MOVED_TO_WEB:
        from stepper.domains.web import hooks as _web_hooks
        return getattr(_web_hooks, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
