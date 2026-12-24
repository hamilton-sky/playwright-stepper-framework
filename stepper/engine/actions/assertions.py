"""
actions/assertions.py — check a fact about the page, or record one.

The assert_* actions fail the step when the page disagrees. The store_* actions
never fail on the value itself; they write it into the ExecutionContext for a
later step's `when:` clause or `${context.var}` interpolation to read.

They live together because they are the same operation either side of a
decision: read something off the page, then either judge it or remember it.
"""

from __future__ import annotations
import asyncio
import logging
import time

from stepper.engine.interfaces import (
    ActionStrategy, StepConfig, StepResult, ExecutionContext,
)
from stepper.engine.actions._common import _fetch_attr
from stepper.engine.params import Param
from stepper.engine.reporter.redact import context_value_for_log, redact_element, redact_text


logger = logging.getLogger(__name__)


class AssertCountAction(ActionStrategy):
    """
    Assert that the number of elements matching selectors == expected.
    Exam requirement: assert_reading_list_count.
    """
    action_name = "assert_count"
    params = (
        Param("expected", "int", one_of="expected",
              doc="The count expected. 0 is a real expectation."),
        Param("expected_from_context", "context_key", one_of="expected",
              doc="Read the expected count from a count stored earlier."),
        Param("delta", "int", default=0, doc="Added to the expected count."),
        Param("selectors", "selector_list",
              doc="Selectors to count; the first that matches anything is used. "
                  "Required unless source is given."),
        Param("source", "text", enum=("context.paginated_data",),
              doc="Count a context list instead of the page."),
    )
    example = {"action": "assert_count", "description": "Three items in the cart",
               "extra": {"selectors": [".cart_item"], "expected": 3}}
    domain      = "web"
    read_only   = True

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        selectors = step.extra.get("selectors", [])
        expected_from_context = step.extra.get("expected_from_context")
        delta = int(step.extra.get("delta", 0))

        # Both halves of the comparison have to come from somewhere. Defaulting
        # either one made `{"action": "assert_count"}` with nothing else assert
        # 0 == 0 and report passed against any page at all.
        if expected_from_context:
            if not context.has_count(expected_from_context):
                return StepResult(
                    step=step,
                    status="failed",
                    error=f"assert_count: missing count key '{expected_from_context}'",
                )
            expected = context.get_count(expected_from_context) + delta
        elif "expected" in step.extra:
            expected = int(step.extra["expected"]) + delta
        else:
            return StepResult(
                step=step,
                status="failed",
                error="assert_count: extra.expected or extra.expected_from_context is "
                      "required — with neither, the step compares 0 against 0 and "
                      "passes whatever the page holds",
            )
        source = step.extra.get("source")

        if source == "context.paginated_data":
            actual = len(context.paginated_data)
        elif source:
            return StepResult(
                step=step,
                status="failed",
                error=f"assert_count: unknown extra.source '{source}' — the only "
                      "source is 'context.paginated_data'; drop it to count selectors",
            )
        elif not selectors:
            return StepResult(
                step=step,
                status="failed",
                error="assert_count: extra.selectors is required when no extra.source "
                      "is given — with neither there is nothing to count and the "
                      "actual is 0 regardless of the page",
            )
        else:
            actual = 0
            for sel in selectors:
                items = await page.query_selector_all(sel)
                if items:
                    actual = len(items)
                    break

        if actual == expected:
            logger.info(f"✓ assert_count: {actual} == {expected}")
            return StepResult(step=step, status="passed")
        else:
            msg = f"assert_count FAILED: expected {expected}, got {actual}"
            logger.error(msg)
            return StepResult(step=step, status="failed", error=msg)


class AssertTextAction(ActionStrategy):
    """Assert that an element's text matches (or contains) an expected value."""
    action_name = "assert_text"
    fields = ("element",)
    params = (
        Param("expected", "text", required=True,
              doc="The text expected. \"\" is a real expectation."),
        Param("contains", "bool", default=False,
              doc="Pass when the element's text contains expected, not equals it."),
    )
    example = {"action": "assert_text", "description": "The heading says Products",
               "element": {"role": "heading", "name": "Products"},
               "extra": {"expected": "Products"}}
    domain      = "web"
    read_only   = True

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        # An absent expected value is a broken step, not a satisfied one. It
        # defaulted to "", which `contains` finds inside every string on earth.
        if "expected" not in step.extra:
            return StepResult(step=step, status="failed",
                              error="assert_text: extra.expected is required — it "
                                    "defaulted to '', which every text contains")

        # strict: an assertion must check the element it names. Under the full
        # cascade a cfg that matches nothing falls through to a description-based
        # match, so the check passes against some other element entirely.
        result = await resolver.resolve(page, step.element, step.description, strict=True)
        if not result.found:
            return StepResult(step=step, status="failed",
                              error=f"assert_text: element not found → {redact_element(step.element)}")

        contains = bool(step.extra.get("contains", False))
        actual   = (await result.locator.first.inner_text()).strip()
        expected = step.extra["expected"]

        if contains:
            passed = expected in actual
        else:
            passed = actual == expected

        actual_display = redact_text(actual, data=True)
        expected_display = redact_text(str(expected), data=True)
        if passed:
            mode = "contains" if contains else "=="
            logger.info(f"✓ assert_text: '{actual_display}' {mode} '{expected_display}'")
            return StepResult(step=step, status="passed")

        mode_str = "to contain" if contains else "to equal"
        msg = f"assert_text FAILED: expected {mode_str} '{expected_display}', got '{actual_display}'"
        logger.error(msg)
        return StepResult(step=step, status="failed", error=msg)


# How much of the element can be seen, 0 to 1. The browser's own IntersectionObserver
# answers, so scrolled-away parts are cut by the window and by every scrolling panel
# around the element, not by the window alone.
_RATIO_IN_VIEW_JS = """el => new Promise(resolve => {
  const seen = new IntersectionObserver(entries => {
    seen.disconnect();
    resolve(entries[0].intersectionRatio);
  });
  seen.observe(el);
})"""


def _ratio_rule(value) -> str | None:
    return None if 0 < value <= 1 else f"{value} is not above 0 and at most 1"


def _positive_rule(value) -> str | None:
    return None if value > 0 else f"{value} is not above 0"


class AssertVisibleAction(ActionStrategy):
    """
    Assert that an element is visible (or hidden if extra.hidden=true).

    "Visible" means rendered: an element scrolled out of the window, or out of a
    scrolling panel, still counts. Set `in_view` to require that a person can see
    it without scrolling, for example after a click that should scroll to it. It
    waits up to `timeout_s` for a smooth scroll to arrive. It cannot see an
    element covered by another one, such as a sticky header.
    """
    action_name = "assert_visible"
    fields = ("element",)
    params = (
        Param("hidden", "bool", default=False, doc="Assert the element is hidden instead."),
        Param("in_view", "bool", default=False,
              doc="Also require the element to be scrolled into view, in the window and in "
                  "every scrolling panel around it. Not together with `hidden`."),
        Param("min_ratio", "number", default=0.95,
              rule=_ratio_rule, rule_doc="be above 0 and at most 1",
              doc="With `in_view`: how much of the element's area must show. Lower it for "
                  "an element taller than the screen or its panel."),
        Param("timeout_s", "number", default=5,
              rule=_positive_rule, rule_doc="be greater than 0",
              doc="With `in_view`: longest wait for the element to scroll into view."),
    )
    example = {"action": "assert_visible", "description": "The cart badge is shown",
               "element": {"css": ".shopping_cart_badge"}}
    domain      = "web"
    read_only   = True

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        hidden = bool(step.extra.get("hidden", False))
        in_view = bool(step.extra.get("in_view", False))
        min_ratio = step.extra.get("min_ratio", 0.95)
        timeout_s = step.extra.get("timeout_s", 5)
        if hidden and in_view:
            return StepResult(step=step, status="failed",
                              error="assert_visible: extra.hidden and extra.in_view contradict "
                                    "each other; use one")
        # strict: an assertion must check the element it names. Under the full
        # cascade a cfg that matches nothing falls through to a description-based
        # match, so the check passes against some other element entirely.
        result = await resolver.resolve(page, step.element, step.description, strict=True)

        if not result.found:
            if hidden:
                logger.info("✓ assert_visible(hidden): element absent, treated as hidden")
                return StepResult(step=step, status="passed")
            return StepResult(step=step, status="failed",
                              error=f"assert_visible: element not found → {step.element}")

        is_visible = await result.locator.first.is_visible()
        expected_visible = not hidden

        if is_visible and in_view:
            ratio = await self._wait_in_view(result.locator.first, min_ratio, timeout_s)
            if ratio < min_ratio:
                msg = (f"assert_visible FAILED: the element is on the page but scrolled out of view: "
                       f"{ratio:.0%} of it shows, expected at least {min_ratio:.0%}")
                logger.error(msg)
                return StepResult(step=step, status="failed", error=msg)

        if is_visible == expected_visible:
            state = "hidden" if hidden else "visible"
            logger.info(f"✓ assert_visible: element is {state}")
            return StepResult(step=step, status="passed")

        expected_state = "hidden" if hidden else "visible"
        actual_state   = "visible" if is_visible else "hidden"
        msg = f"assert_visible FAILED: expected {expected_state}, element is {actual_state}"
        logger.error(msg)
        return StepResult(step=step, status="failed", error=msg)

    @staticmethod
    async def _wait_in_view(locator, min_ratio: float, timeout_s: float) -> float:
        """The share of the element in view, once it reaches min_ratio or time is up."""
        deadline = time.monotonic() + timeout_s
        while True:
            ratio = await locator.evaluate(_RATIO_IN_VIEW_JS)
            if ratio >= min_ratio or time.monotonic() >= deadline:
                return ratio
            await asyncio.sleep(0.1)


class StoreCountAction(ActionStrategy):
    """
    Store the count of elements matching selectors in context.
    Useful for "count before + delta" assertions.
    """
    action_name = "store_count"
    params = (
        Param("selectors", "selector_list", required=True,
              doc="Selectors to count; the first that matches anything is used."),
        Param("context_key", "context_key", default="count_before",
              doc="Where the count is stored, for assert_count's expected_from_context."),
    )
    example = {"action": "store_count", "description": "Remember how many rows there are",
               "extra": {"selectors": ["tr.row"], "context_key": "rows_before"}}
    domain      = "web"
    read_only   = True

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        selectors = step.extra.get("selectors", [])
        context_key = step.extra.get("context_key", "count_before")

        if not selectors:
            return StepResult(
                step=step,
                status="failed",
                error="store_count: missing extra.selectors",
            )

        actual = 0
        for sel in selectors:
            try:
                items = await page.query_selector_all(sel)
                actual = max(actual, len(items))
            except Exception as exc:
                logger.debug("store_count selector failed (%s)", type(exc).__name__)

        context.set_count(context_key, actual)
        logger.info(f"✓ store_count: {context_key}={actual}")
        return StepResult(step=step, status="passed")


class StoreAction(ActionStrategy):
    """Store an element's text (or attribute) in context under extra.key."""
    action_name = "store"
    fields = ("element",)
    params = (
        Param("key", "context_key", required=True, doc="Where the value is stored."),
        Param("attr", "text", default="innerText",
              doc="What to read: innerText, or an attribute name."),
    )
    example = {"action": "store", "description": "Remember the order number",
               "element": {"css": ".order-id"}, "extra": {"key": "order_id"}}
    domain      = "web"
    read_only   = True

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        key = step.extra.get("key")
        if not key:
            return StepResult(step=step, status="failed",
                              error="store: missing extra.key")

        # strict, for the same reason as the assertions and with a longer tail:
        # a value read off the wrong element is stored under the right name, and
        # every `when:` clause and assertion downstream then reasons about it.
        result = await resolver.resolve(page, step.element, step.description, strict=True)
        if not result.found:
            return StepResult(step=step, status="failed",
                              error=f"store: element not found → {step.element}")

        attr  = step.extra.get("attr", "innerText")
        value = await _fetch_attr(result.locator.first, attr)

        context.store(key, value)
        logger.info("✓ store: %s=%r", key, context_value_for_log(key, value))
        return StepResult(step=step, status="passed", output={key: value})
