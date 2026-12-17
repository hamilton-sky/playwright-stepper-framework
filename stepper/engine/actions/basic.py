"""
actions/basic.py — the page primitives.

One interaction each, on one element or one page: go somewhere, click, type,
hover, choose, wait, scroll, press a key, capture the screen. Nothing here
dispatches a sub-step or reads the execution context.

Pattern: Strategy + Template Method — the execute() skeleton lives on
ActionStrategy, every class below overrides _execute() only.

**A not-found element fails the step; it does not skip it.** These actions used
to report a skip when the resolver found nothing, which is the same status a
false `when:` clause produces for a step deliberately not run. A report
could not tell "we chose not to" from "we tried and could not", and because
`success_rate` is `passed / (passed + failed)` and the CLI exits on
`any(status == "failed")`, a click on an element that did not exist produced:

    {"passed": 1, "failed": 0, "skipped": 1, "success_rate": 1.0}   exit=0

Seven call sites across five actions had it. `skipped` now means one thing only:
a step that was deliberately not run. The healer is unaffected — StepRunner
fires it on `status in ("failed", "skipped")`, so the new status still heals.
"""

from __future__ import annotations
import asyncio
import logging
import re
from pathlib import Path

from poms.shared.diagnostics import safe_fill_failure
from stepper.engine.interfaces import (
    ActionStrategy, StepConfig, StepResult, ExecutionContext,
    CONFIDENCE_AUTO, CONFIDENCE_WARN,
)
from stepper.engine.actions._common import _wait_for, _checked_input_value, _strict
from stepper.engine.params import Param
from stepper.engine.reporter.redact import MASK, redact_element, register_form_value

logger = logging.getLogger(__name__)


#: A URL that already names its scheme — http, https, file, about, data.
#: The test used to be `url.startswith("http")`, which reads as "is this
#: absolute?" and is not: it prepended https:// to `file:///tmp/x.html`,
#: producing `https://file///tmp/x.html`, and it left `httpbin.org` alone
#: because the *hostname* happens to begin with "http". Matching a scheme
#: asks the question that was meant. Bare hostnames and bare paths still get
#: https:// exactly as before.
_HAS_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:")


class NavigateAction(ActionStrategy):
    """
    Navigate to a URL and wait for the page to load.
    Handles both absolute URLs and relative paths.
    """
    action_name = "navigate"
    fields = ("url", "input_value", "wait_for")
    params = ()
    example = {"action": "navigate", "description": "Open the home page",
               "url": "{{base_url}}/"}
    domain      = "web"

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        url = step.input_value or step.url
        if not _HAS_SCHEME.match(url):
            url = f"https://{url}"

        logger.info(f"→ navigate: {url}")
        await page.goto(url, wait_until="domcontentloaded", timeout=30_000)

        if step.wait_for:
            await _wait_for(page, step.wait_for)

        return StepResult(step=step, status="passed")


class ClickAction(ActionStrategy):
    """
    Find an element via the cascade resolver and click it.
    Applies the confidence gate before acting.
    """
    action_name = "click"
    fields = ("element", "wait_for")
    params = (
        Param("force", "bool", default=False,
              doc="Click even when Playwright's actionability checks would wait."),
        Param("js_click", "bool", default=False,
              doc="Click through element.click() in the page, which reaches hidden elements."),
        Param("strict", "bool", default=False,
              doc="Resolve the element the way an assertion does: no fuzzy fallbacks."),
    )
    example = {"action": "click", "description": "Click the Login button",
               "element": {"role": "button", "name": "Login"}}
    domain      = "web"

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        _, err = _checked_input_value(step)
        if err:
            return err
        # js_click reaches anything (a hidden dropdown button); force skips
        # Playwright's enabled checks but still needs a box to click. Each
        # tells the fallbacks which checks the click itself will skip.
        extra = step.extra or {}
        fit = ("click_js" if extra.get("js_click")
               else "click_force" if extra.get("force") else "click")
        result = await resolver.resolve(page, step.element, step.description,
                                        action=fit, strict=_strict(step))

        if not result.found:
            return StepResult(step=step, status="failed",
                              error=f"Element not found → {result.method}")

        if result.confidence < CONFIDENCE_WARN:
            # Below the gate the click does not happen, so this is a step that
            # did not act — the same thing a not-found element is. It used to
            # report `warned`, which no counter reads: `success_rate` is
            # passed/(passed+failed), the CLI exits on `any(failed)`, and the
            # heal loop fires on failed-or-skipped. A step the healer exists to
            # rescue was dropped silently instead.
            return StepResult(
                step=step, status="failed", confidence=result.confidence,
                error=f"Low confidence {result.confidence:.0%} (below "
                      f"{CONFIDENCE_WARN:.0%}) → not clicked",
            )

        if result.confidence < CONFIDENCE_AUTO:
            logger.warning(f"Medium confidence {result.confidence:.0%} → attempting")

        force = step.extra.get("force", False) if step.extra else False
        js_click = step.extra.get("js_click", False) if step.extra else False

        if js_click:
            # JavaScript click bypasses all Playwright actionability checks,
            # including display:none — needed for hidden dropdown buttons.
            await result.locator.first.evaluate("el => el.click()")
            logger.info(f"✓ js_click via {result.method} ({result.confidence:.0%})")
        else:
            if not force:
                await result.locator.scroll_into_view_if_needed()
            await result.locator.click(timeout=5_000, force=force)
            logger.info(f"✓ click via {result.method} ({result.confidence:.0%})")

        if step.wait_for:
            await _wait_for(page, step.wait_for)

        return StepResult(step=step, status="passed", confidence=result.confidence)


class FillAction(ActionStrategy):
    """
    Find an input element and type a value into it — nothing else.

    Pressing Enter is opt-in: `extra.press_enter: true`. It used to be the
    default, which made every fill a possible form submit: in the SauceDemo
    heal workflows, filling the password submitted the login before the
    "Click the Login button" step ran, so that click had never been tested.
    A multi-field form wants no Enter until its last field; a search box that
    submits on Enter says so.
    """
    action_name = "fill"
    fields = ("element", "input_value", "wait_for")
    params = (
        Param("press_enter", "bool", default=False, doc="Press Enter after filling."),
        Param("strict", "bool", default=False,
              doc="Resolve the element the way an assertion does: no fuzzy fallbacks."),
    )
    example = {"action": "fill", "description": "Type the search query",
               "element": {"placeholder": "Search"}, "input_value": "dune"}
    domain      = "web"

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        value, err = _checked_input_value(step)
        if err:
            return err

        register_form_value(value)
        result = await resolver.resolve(page, step.element, step.description,
                                        action="fill", strict=_strict(step))

        if not result.found:
            return StepResult(step=step, status="failed",
                              error=f"Element not found → {result.method}")

        await result.locator.scroll_into_view_if_needed()
        try:
            await result.locator.fill(value, timeout=5_000)
        except Exception as exc:
            element = redact_element(step.element or {})
            locator = element.get("css") or element.get("xpath") or repr(element)
            failure = safe_fill_failure(exc, locator, operation="Locator.fill")
        else:
            failure = None
        if failure is not None:
            raise failure from None
        if step.extra.get("press_enter", False):
            await result.locator.press("Enter")
        logger.info("✓ fill '%s' via %s", MASK, result.method)

        if step.wait_for:
            await _wait_for(page, step.wait_for)

        return StepResult(step=step, status="passed", confidence=result.confidence)


class HoverAction(ActionStrategy):
    """
    Hover over an element (triggers CSS :hover, opens hover menus).
    read_only because hover produces no side-effects on its own.
    """
    action_name = "hover"
    fields = ("element", "wait_for")
    params = (
        Param("strict", "bool", default=False,
              doc="Resolve the element the way an assertion does: no fuzzy fallbacks."),
    )
    example = {"action": "hover", "description": "Hover the account menu",
               "element": {"role": "button", "name": "Account"}}
    domain      = "web"
    read_only   = True

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        result = await resolver.resolve(page, step.element, step.description,
                                        action="hover", strict=_strict(step))

        if not result.found:
            return StepResult(step=step, status="failed",
                              error=f"Element not found → {result.method}")

        await result.locator.first.hover(timeout=5_000)
        logger.info(f"✓ hover via {result.method} ({result.confidence:.0%})")

        if step.wait_for:
            await _wait_for(page, step.wait_for)

        return StepResult(step=step, status="passed", confidence=result.confidence)


class SelectAction(ActionStrategy):
    """
    Select an option from a <select> dropdown.

    Resolution priority for the option to select (checked in order):
      1. extra.label  — visible option text  e.g. "United States"
      2. extra.index  — 0-based integer index
      3. input_value  — option value attribute  e.g. "us"

    JSON usage:
      { "action": "select",
        "element": { "label": "Country" },
        "input_value": "us" }

      { "action": "select",
        "element": { "css": "#sort-order" },
        "extra": { "label": "Newest first" } }
    """
    action_name = "select"
    fields = ("element", "input_value", "wait_for")
    params = (
        Param("label", "text", doc="Visible option text. Tried first."),
        Param("index", "int", doc="0-based option index. Tried when no label is given."),
        Param("strict", "bool", default=False,
              doc="Resolve the element the way an assertion does: no fuzzy fallbacks."),
    )
    example = {"action": "select", "description": "Sort by newest",
               "element": {"label": "Sort"}, "extra": {"label": "Newest first"}}
    domain      = "web"

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        result = await resolver.resolve(page, step.element, step.description,
                                        action="select", strict=_strict(step))

        if not result.found:
            return StepResult(step=step, status="failed",
                              error=f"Element not found → {result.method}")

        label = step.extra.get("label")
        index = step.extra.get("index")
        value = step.input_value or ""

        try:
            if label is not None:
                await result.locator.first.select_option(label=str(label), timeout=5_000)
                chosen = f"label={label!r}"
            elif index is not None:
                await result.locator.first.select_option(index=int(index), timeout=5_000)
                chosen = f"index={index}"
            else:
                await result.locator.first.select_option(value=value, timeout=5_000)
                chosen = f"value={value!r}"
        except Exception as e:
            return StepResult(step=step, status="failed", error=str(e))

        logger.info(f"✓ select {chosen} via {result.method} ({result.confidence:.0%})")

        if step.wait_for:
            await _wait_for(page, step.wait_for)

        return StepResult(step=step, status="passed", confidence=result.confidence)


def _seconds_rule(value) -> str | None:
    if isinstance(value, bool) or not 0 < value <= 600:
        return f"{value!r} is not between 0 and 600 seconds"
    return None


class WaitAction(ActionStrategy):
    """Wait for a selector, URL fragment, or a number of seconds."""
    action_name = "wait"
    fields = ("wait_for", "input_value")
    params = (
        Param("seconds", "number",
              doc="Wait this many seconds, e.g. to let a video play or an animation "
                  "end. Without it, the step waits for wait_for, or 2 seconds.",
              rule=_seconds_rule, rule_doc="more than 0 and at most 600"),
    )
    example = {"action": "wait", "description": "Wait for the results list",
               "wait_for": "#results"}
    domain      = "web"

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        seconds = (step.extra or {}).get("seconds")
        if seconds is not None:
            why = _seconds_rule(seconds) if isinstance(seconds, (int, float)) else \
                f"{seconds!r} is not a number"
            if why:
                return StepResult(step=step, status="failed", error=f"wait: seconds {why}")
            await asyncio.sleep(float(seconds))
            return StepResult(step=step, status="passed")
        target = step.wait_for or step.input_value
        if target:
            await _wait_for(page, target)
        else:
            await asyncio.sleep(2)
        return StepResult(step=step, status="passed")


class ScrollToAction(ActionStrategy):
    """Scroll a located element into the viewport. Used by healer step injection."""
    action_name = "scroll_to"
    fields = ("element",)
    params = ()
    example = {"action": "scroll_to", "description": "Scroll to the footer",
               "element": {"role": "contentinfo"}}
    domain      = "web"
    read_only   = True

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        if not step.element:
            return StepResult(step=step, status="failed",
                              error="scroll_to: no element specified")
        result = await resolver.resolve(page, step.element, step.description)
        if not result.found:
            return StepResult(step=step, status="failed",
                              error=f"scroll_to: element not found → {step.element}")
        await result.locator.first.scroll_into_view_if_needed()
        logger.info(f"✓ scroll_to via {result.method}")
        return StepResult(step=step, status="passed")


class KeyboardPressAction(ActionStrategy):
    """Press a keyboard key, optionally focused on a resolved element."""
    action_name = "keyboard_press"
    fields = ("element", "input_value")
    params = (
        Param("key", "text", doc="The key to press, e.g. Enter or Control+A. "
              "input_value is used when this is absent."),
    )
    example = {"action": "keyboard_press", "description": "Press Escape",
               "extra": {"key": "Escape"}}
    domain      = "web"

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        key = step.extra.get("key") or step.input_value
        if not key:
            return StepResult(step=step, status="failed",
                              error="keyboard_press: missing key (extra.key or input_value)")

        if step.element:
            result = await resolver.resolve(page, step.element, step.description)
            if not result.found:
                return StepResult(step=step, status="failed",
                                  error=f"keyboard_press: element not found → {step.element}")
            await result.locator.first.press(key)
            logger.info(f"✓ keyboard_press: '{key}' on {result.method}")
        else:
            await page.keyboard.press(key)
            logger.info(f"✓ keyboard_press: '{key}' (global)")

        return StepResult(step=step, status="passed")


_SHOT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")


def _shot_name_rule(value) -> str | None:
    name = value[:-4] if isinstance(value, str) and value.lower().endswith(".png") else value
    if not isinstance(name, str) or not _SHOT_NAME.match(name):
        return ("use letters, digits, '.', '_' and '-' only (at most 120), starting with a "
                "letter or digit; no folders")
    return None


class WebScreenshotAction(ActionStrategy):
    """
    Save a named PNG of the page under this run's screenshots folder.

    `screenshot` names a file by whatever the author typed and shoots the visible
    window. This one is for evidence a person or a gate reads back: the name is
    checked (no folders, so a flow cannot write outside the run's artifacts), the
    shot is the whole page by default, and a missing name is a failed step rather
    than a file called `screenshot_<description>.png`. Run it at another viewport
    with `run --viewport 390x844@mobile`.
    """
    action_name = "web_screenshot"
    params = (
        Param("name", "text", required=True,
              rule=_shot_name_rule,
              rule_doc="use letters, digits, '.', '_' and '-' only, with no folders — "
                       "'.png' is added when missing",
              doc="File name of the PNG, saved in the run's screenshots folder."),
        Param("full_page", "bool", default=True,
              doc="Capture the whole scrollable page. False captures the visible window."),
    )
    example = {"action": "web_screenshot", "description": "Capture the phone list page",
               "extra": {"name": "orders-list-phone"}}
    domain      = "web"
    read_only   = True

    def __init__(self, screenshots_dir: Path = Path("artifacts/screenshots")):
        self._screenshots_dir = screenshots_dir

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        name = step.extra.get("name")
        if not isinstance(name, str) or not name.strip():
            return StepResult(step=step, status="failed",
                              error="web_screenshot requires extra.name — the file name to save")
        problem = _shot_name_rule(name.strip())
        if problem:
            return StepResult(step=step, status="failed",
                              error=f"web_screenshot: extra.name {name!r} is not a file name: {problem}")
        name = name.strip()
        if not name.lower().endswith(".png"):
            name += ".png"
        full_page = step.extra.get("full_page", True)
        path = self._screenshots_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=str(path), full_page=bool(full_page), animations="disabled")
        logger.info(f"web_screenshot: {path}")
        return StepResult(step=step, status="passed", screenshot=str(path),
                          output={"path": str(path), "full_page": bool(full_page)})


class ScreenshotAction(ActionStrategy):
    """Take a screenshot and save it to screenshots/."""
    action_name = "screenshot"
    params = (
        Param("filename", "text", doc="File name for the screenshot. Default "
              "screenshot_<label>.png."),
    )
    example = {"action": "screenshot", "description": "Capture the cart",
               "extra": {"filename": "cart.png"}}
    domain      = "web"
    read_only   = True

    def __init__(self, screenshots_dir: Path = Path("artifacts/screenshots")):
        self._screenshots_dir = screenshots_dir

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        label = (step.description or step.action).lower().replace(" ", "_")[:40]
        name = step.extra.get("filename") or f"screenshot_{label}.png"
        path = str(self._screenshots_dir / name)
        await page.screenshot(path=path, full_page=False)
        logger.info(f"📸 screenshot: {path}")
        return StepResult(step=step, status="passed", screenshot=path)
