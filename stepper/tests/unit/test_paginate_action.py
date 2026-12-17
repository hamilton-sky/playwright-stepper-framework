"""
PaginateAction — the loop bounds, both navigation styles, and the stop conditions.

This action drives ExtractDataAction in a while-loop across pages. Its caps are
the only thing standing between a workflow and an unbounded crawl, and its
`limit` arithmetic (shrinking as items accumulate) is easy to get subtly wrong.

No browser — the page and the extract action are stubs.
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from stepper.engine.actions.strategies import PaginateAction
from stepper.engine.interfaces import ActionFactory, ActionStrategy, ExecutionContext, StepConfig, StepResult


# ── Doubles ───────────────────────────────────────────────────────────────────

class FakeExtract(ActionStrategy):
    """
    Stands in for extract_data: yields a canned batch per call and records the
    limit it was handed, which is how paginate communicates its remaining budget.
    """

    action_name = "extract_data"
    read_only = True

    def __init__(self, batches):
        self._batches = list(batches)
        self.limits: list = []
        self.calls = 0

    async def _execute(self, page, step, resolver, context, behaviour=None):
        limit = step.extra.get("limit")
        self.limits.append(limit)
        batch = self._batches[self.calls] if self.calls < len(self._batches) else []
        self.calls += 1
        # The real ExtractDataAction slices to `limit`; a fake that ignores it
        # would let paginate appear to overshoot max_items when it does not.
        context.extracted_data = list(batch)[:limit] if limit is not None else list(batch)
        return StepResult(step=step, status="passed")


class FailingExtract(ActionStrategy):
    action_name = "extract_data"
    read_only = True

    async def _execute(self, page, step, resolver, context, behaviour=None):
        context.extracted_data = []
        return StepResult(step=step, status="failed", error="selector missing")


class FakeFactory(ActionFactory):
    def __init__(self, action):
        self._action = action

    def create(self, action_name):
        assert action_name == "extract_data"
        return self._action


@pytest.fixture
def page():
    p = MagicMock()
    p.url = "https://openlibrary.org/search/page1"
    p.goto = AsyncMock()
    p.wait_for_load_state = AsyncMock()
    return p


def next_button(enabled=True, visible=True):
    btn = MagicMock()
    btn.is_enabled = AsyncMock(return_value=enabled)
    btn.is_visible = AsyncMock(return_value=visible)
    btn.click = AsyncMock()
    return btn


def paginate(page, extract_action, **extra):
    extra.setdefault("extract_config", {"selector": ".result"})
    step = StepConfig(action="paginate", description="paginate", extra=extra)
    ctx = ExecutionContext()
    action = PaginateAction(FakeFactory(extract_action))
    result = asyncio.run(action.execute(page, step, MagicMock(), ctx))
    return result, ctx


# ── Required input ────────────────────────────────────────────────────────────

def test_a_missing_extract_selector_fails(page):
    step = StepConfig(action="paginate", description="p", extra={"extract_config": {}})
    action = PaginateAction(FakeFactory(FakeExtract([])))

    result = asyncio.run(action.execute(page, step, MagicMock(), ExecutionContext()))

    assert result.status == "failed"
    assert "extract_config.selector" in result.error


def test_neither_navigation_style_fails(page):
    result, _ = paginate(page, FakeExtract([["a"]]))

    assert result.status == "failed"
    assert "next_button_selector or next_url_pattern" in result.error


# ── URL-based pagination ──────────────────────────────────────────────────────

def test_url_pagination_accumulates_across_pages(page):
    extract = FakeExtract([["a", "b"], ["c"], []])

    result, ctx = paginate(page, extract,
                           next_url_pattern="/search?page={{page_num}}",
                           max_pages=3)

    assert result.status == "passed"
    assert ctx.paginated_data == ["a", "b", "c"]


def test_url_pagination_substitutes_the_page_number(page):
    extract = FakeExtract([["a"], ["b"], []])

    paginate(page, extract, next_url_pattern="/search?page={{page_num}}", max_pages=3)

    visited = [c.args[0] for c in page.goto.await_args_list]
    assert visited[0].endswith("/search?page=2")
    assert visited[1].endswith("/search?page=3")


def test_an_absolute_next_url_is_used_as_given(page):
    extract = FakeExtract([["a"], []])

    paginate(page, extract,
             next_url_pattern="https://elsewhere.test/p{{page_num}}", max_pages=2)

    assert page.goto.await_args_list[0].args[0] == "https://elsewhere.test/p2"


def test_pagination_stops_when_navigation_fails(page):
    page.goto = AsyncMock(side_effect=RuntimeError("404"))
    extract = FakeExtract([["a"], ["b"]])

    result, ctx = paginate(page, extract,
                           next_url_pattern="/p{{page_num}}", max_pages=5)

    assert result.status == "passed"
    assert ctx.paginated_data == ["a"]     # only the first page was read
    assert extract.calls == 1


# ── Button-based pagination ───────────────────────────────────────────────────

def test_button_pagination_clicks_through(page):
    page.locator = MagicMock(return_value=next_button())
    extract = FakeExtract([["a"], ["b"], []])

    result, ctx = paginate(page, extract, next_button_selector=".next", max_pages=3)

    assert result.status == "passed"
    assert ctx.paginated_data == ["a", "b"]


@pytest.mark.parametrize("enabled,visible", [(False, True), (True, False), (False, False)])
def test_pagination_stops_when_the_next_button_is_not_clickable(enabled, visible, page):
    page.locator = MagicMock(return_value=next_button(enabled=enabled, visible=visible))
    extract = FakeExtract([["a"], ["b"]])

    result, ctx = paginate(page, extract, next_button_selector=".next", max_pages=5)

    assert result.status == "passed"
    assert ctx.paginated_data == ["a"]
    assert extract.calls == 1


def test_pagination_stops_when_the_button_lookup_raises(page):
    page.locator = MagicMock(side_effect=RuntimeError("detached"))
    extract = FakeExtract([["a"], ["b"]])

    _, ctx = paginate(page, extract, next_button_selector=".next", max_pages=5)

    assert ctx.paginated_data == ["a"]


# ── Caps ──────────────────────────────────────────────────────────────────────

def test_max_pages_bounds_the_loop(page):
    extract = FakeExtract([["a"], ["b"], ["c"], ["d"], ["e"]])

    _, ctx = paginate(page, extract, next_url_pattern="/p{{page_num}}", max_pages=2)

    assert extract.calls == 2
    assert ctx.paginated_data == ["a", "b"]


def test_max_items_bounds_the_total(page):
    extract = FakeExtract([["a", "b"], ["c", "d"], ["e", "f"]])

    _, ctx = paginate(page, extract, next_url_pattern="/p{{page_num}}",
                      max_pages=10, max_items=3)

    assert ctx.paginated_data == ["a", "b", "c"]   # exactly the budget
    assert extract.calls == 2                      # stopped once it was met


def test_the_extract_limit_shrinks_as_items_accumulate(page):
    """Each page is only allowed to fetch the remaining budget."""
    extract = FakeExtract([["a", "b"], ["c"], []])

    paginate(page, extract, next_url_pattern="/p{{page_num}}",
             max_pages=3, max_items=5)

    assert extract.limits[0] == 5      # nothing collected yet
    assert extract.limits[1] == 3      # two already collected


def test_an_explicit_extract_limit_is_respected_when_smaller(page):
    extract = FakeExtract([["a"], []])

    paginate(page, extract,
             extract_config={"selector": ".r", "limit": 2},
             next_url_pattern="/p{{page_num}}", max_pages=2, max_items=100)

    assert extract.limits[0] == 2


# ── Extraction failures ───────────────────────────────────────────────────────
#
# An empty page and a failed extraction used to look the same: both ended the
# loop and the step passed, so a selector that stopped matching after a
# redesign produced a green run with no data. A page whose extraction *passed*
# with no items is the end of the results and stays a pass; an extraction that
# *failed* fails the paginate step (0.2.0).

class ScriptedExtract(ActionStrategy):
    """One entry per page: a list of items (passed) or an error string (failed)."""

    action_name = "extract_data"
    read_only = True

    def __init__(self, pages):
        self._pages = list(pages)
        self.calls = 0

    async def _execute(self, page, step, resolver, context, behaviour=None):
        entry = self._pages[self.calls] if self.calls < len(self._pages) else []
        self.calls += 1
        if isinstance(entry, str):
            context.extracted_data = []
            return StepResult(step=step, status="failed", error=entry)
        context.extracted_data = list(entry)
        return StepResult(step=step, status="passed")


def test_a_failed_extraction_on_the_first_page_fails_the_step(page):
    result, ctx = paginate(page, FailingExtract(),
                           next_url_pattern="/p{{page_num}}", max_pages=2)

    assert result.status == "failed"
    assert "page 1" in result.error
    assert "selector missing" in result.error
    assert ctx.paginated_data == []


def test_a_failed_extraction_after_good_pages_fails_and_keeps_their_items(page):
    extract = ScriptedExtract([["a", "b"], ["c"], "Timeout 10000ms exceeded"])

    result, ctx = paginate(page, extract, next_url_pattern="/p{{page_num}}", max_pages=5)

    assert result.status == "failed"
    assert "page 3" in result.error and "Timeout 10000ms" in result.error
    assert "2 earlier page(s)" in result.error
    # The pages read before the failure are kept, as documented.
    assert ctx.paginated_data == ["a", "b", "c"]
    assert extract.calls == 3
    assert page.goto.await_count == 2          # no navigation past the failure


def test_a_failed_extraction_with_button_pagination_fails(page):
    page.locator = MagicMock(return_value=next_button())
    extract = ScriptedExtract([["a"], "selector missing"])

    result, ctx = paginate(page, extract, next_button_selector=".next", max_pages=5)

    assert result.status == "failed"
    assert ctx.paginated_data == ["a"]


def test_an_empty_first_page_passes_with_no_items(page):
    extract = ScriptedExtract([[]])

    result, ctx = paginate(page, extract, next_url_pattern="/p{{page_num}}", max_pages=5)

    assert result.status == "passed"
    assert ctx.paginated_data == []
    assert extract.calls == 1                  # an empty page is the end
    assert page.goto.await_count == 0


def test_an_empty_page_after_good_pages_ends_the_crawl_and_passes(page):
    extract = ScriptedExtract([["a"], ["b"], [], ["never"]])

    result, ctx = paginate(page, extract, next_url_pattern="/p{{page_num}}", max_pages=10)

    assert result.status == "passed"
    assert ctx.paginated_data == ["a", "b"]
    assert extract.calls == 3


def test_ordinary_pages_up_to_max_pages_pass(page):
    extract = ScriptedExtract([["a"], ["b"], ["c"], ["d"]])

    result, ctx = paginate(page, extract, next_url_pattern="/p{{page_num}}", max_pages=3)

    assert result.status == "passed"
    assert ctx.paginated_data == ["a", "b", "c"]
    assert extract.calls == 3


def test_reaching_max_items_before_a_failing_page_passes(page):
    extract = ScriptedExtract([["a", "b"], "would fail"])

    result, ctx = paginate(page, extract, next_url_pattern="/p{{page_num}}",
                           max_pages=5, max_items=2)

    assert result.status == "passed"
    assert ctx.paginated_data == ["a", "b"]
    assert extract.calls == 1                  # the failing page is never read


def test_the_error_does_not_echo_page_content(page):
    """The reason is bounded: a huge extraction error is cut, not copied whole."""
    extract = ScriptedExtract(["x" * 5000])

    result, _ = paginate(page, extract, next_url_pattern="/p{{page_num}}", max_pages=2)

    assert result.status == "failed"
    assert len(result.error) < 600


async def test_url_pagination_runs_through_the_runner_with_page_num_left_to_it(page):
    """The runner resolves {{name}} before dispatch and failed paginate on its
    own {{page_num}} as an unresolved reference, so URL pagination never ran
    from a workflow. Other references in the step still resolve."""
    from stepper.engine.runner.step_runner import StepRunner

    extract = ScriptedExtract([["a"], ["b"], []])

    class Factory(ActionFactory):
        def create(self, name):
            return {"paginate": PaginateAction(self), "extract_data": extract}[name]

    ctx = ExecutionContext()
    ctx.store("section", "fiction")
    runner = StepRunner(page=page, action_factory=Factory(), resolver=MagicMock(),
                        reporter=MagicMock(), hooks={})
    results, ctx = await runner.run([
        StepConfig(action="paginate", description="crawl",
                   extra={"extract_config": {"selector": ".r"},
                          "next_url_pattern": "/{{section}}?page={{page_num}}",
                          "max_pages": 5}),
    ], ctx)

    assert results[0].status == "passed", results[0].error
    assert ctx.paginated_data == ["a", "b"]
    assert page.goto.await_args_list[0].args[0].endswith("/fiction?page=2")


def test_page_num_survives_inside_a_for_each_item_child():
    """The same reference one level down: a paginate inside for_each_item."""
    from stepper.engine.runner.step_runner import _resolve_context_vars

    ctx = ExecutionContext()
    ctx.store("section", "fiction")
    step = StepConfig(action="for_each_item", description="each", extra={
        "steps": [{"action": "paginate", "description": "crawl",
                   "extra": {"extract_config": {"selector": ".r"},
                             "next_url_pattern": "/{{section}}?page={{page_num}}"}}]})

    resolved, missing = _resolve_context_vars(step, ctx)

    assert missing == []
    child = resolved.extra["steps"][0]["extra"]
    assert child["next_url_pattern"] == "/fiction?page={{page_num}}"


def test_page_num_outside_next_url_pattern_is_still_a_missing_reference():
    from stepper.engine.runner.step_runner import _resolve_context_vars

    step = StepConfig(action="paginate", description="crawl", extra={
        "extract_config": {"selector": ".r", "context_key": "{{page_num}}"},
        "next_url_pattern": "/p{{page_num}}"})

    _, missing = _resolve_context_vars(step, ExecutionContext())

    assert missing == ["page_num"]


async def test_a_failed_extraction_reaches_the_ci_summary_and_exit_code(page):
    """Through the real runner: continue_on_failure runs the next step, and the
    failure still lands in the CI JSON and the process exit code."""
    from stepper.bootstrap.pipeline import _build_ci_summary
    from stepper.cli import _exit_code
    from stepper.engine.runner.step_runner import StepRunner

    extract = ScriptedExtract([["a"], "selector missing"])

    class After(ActionStrategy):
        action_name = "after"
        calls = 0

        async def _execute(self, page, step, resolver, context, behaviour=None):
            After.calls += 1
            return StepResult(step=step, status="passed")

    class Factory(ActionFactory):
        def create(self, name):
            return {"paginate": PaginateAction(self), "extract_data": extract,
                    "after": After()}[name]

    runner = StepRunner(page=page, action_factory=Factory(), resolver=MagicMock(),
                        reporter=MagicMock(),
                        hooks={}, conditions=None)
    results, ctx = await runner.run([
        StepConfig(action="paginate", description="crawl", continue_on_failure=True,
                   extra={"extract_config": {"selector": ".r"},
                          "next_url_pattern": "/p{{page_num}}", "max_pages": 5}),
        StepConfig(action="after", description="after"),
    ])

    assert [r.status for r in results] == ["failed", "passed"]
    assert After.calls == 1
    assert ctx.paginated_data == ["a"]
    summary = _build_ci_summary(results, "wf.json", None, 0.1)
    assert summary["failed"] == 1 and summary["passed"] == 1
    assert "page 2" in summary["steps"][0]["error"]
    assert _exit_code(results) == 1


def test_results_land_in_paginated_data(page):
    extract = FakeExtract([["a"], []])

    _, ctx = paginate(page, extract, next_url_pattern="/p{{page_num}}", max_pages=2)

    assert ctx.paginated_data == ["a"]
    assert ctx.extracted_data == []     # the last page's batch was empty
