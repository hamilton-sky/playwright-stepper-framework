"""
domains/web/hooks.py — the web domain's per-step hooks.

What runs around every browser step: a CAPTCHA probe before it and an
auto-screenshot after. The StepHook contract they implement is the engine's
(engine/runner/hooks.py); these two are the browser's, so they live here.
"""

from __future__ import annotations

import logging
from pathlib import Path

from poms.shared.diagnostics import log_swallowed
from stepper.engine.interfaces import StepConfig, StepResult
from stepper.engine.runner.hooks import StepHook

logger = logging.getLogger(__name__)


class CaptchaHook(StepHook):
    """
    Web domain — fail fast with a clear message when a CAPTCHA wall appears.

    This was `AntiDetection.detect_captcha` hard-wired into _run_step. The
    detector already swallows per-selector errors internally, so a session that
    is not a Playwright page returns None here rather than raising.
    """

    async def before(self, session, step: StepConfig, idx: int) -> StepResult | None:
        from stepper.domains.web.anti_detection import AntiDetection

        captcha = await AntiDetection.detect_captcha(session)
        if not captcha:
            return None
        return StepResult(
            step=step, status="failed",
            error=f"CAPTCHA detected before step — manual intervention required ({captcha})",
        )


class ScreenshotHook(StepHook):
    """
    Web domain — capture page state after each step, unless the action already
    produced a screenshot of its own or the step opted out with
    skip_screenshot.

    A missing screenshots_dir disables it entirely, which is how `validate` and
    the unit suite run without writing anything.

    `policy` is the run's screenshot setting (`run --screenshots`):
    "every" takes one after each step; "failures" only after a step that
    failed or was healed — the hook runs after the retry and heal loops, so
    the status it sees is final. A screenshot an action took itself (a
    `screenshot` step, the healer's annotated shot) is kept either way.
    """

    POLICIES = ("every", "failures")

    def __init__(self, screenshots_dir: Path | None = None, policy: str = "every"):
        if policy not in self.POLICIES:
            raise ValueError(f"screenshot policy must be one of {self.POLICIES}, not {policy!r}")
        self._dir = Path(screenshots_dir) if screenshots_dir is not None else None
        self._policy = policy

    async def after(self, session, step: StepConfig, result: StepResult, idx: int) -> None:
        if not self._dir or result.screenshot or step.skip_screenshot:
            return
        if self._policy == "failures" and result.status not in ("failed", "healed"):
            return
        try:
            safe_action = step.action.replace("/", "_").replace("\\", "_")
            shot_path = self._dir / f"step_{idx+1:02d}_{safe_action}.png"
            await session.screenshot(path=str(shot_path), full_page=False)
            result.screenshot = str(shot_path)
        except Exception as _e:
            log_swallowed(f"ScreenshotHook.after[step {idx+1}]", _e, logger)


def default_web_hooks(screenshots_dir: Path | None = None, *,
                      screenshots: str = "every") -> list[StepHook]:
    """
    The pair StepRunner used to hard-wire, in the order it ran them.

    Registered as the web domain's hooks in domains/web/session.py, which is how
    every browser run in the tree gets them. StepRunner itself defaults to no
    hooks: a runner that knows which domain it is running is the thing this
    whole seam exists to undo.
    """
    return [CaptchaHook(), ScreenshotHook(screenshots_dir, screenshots)]
