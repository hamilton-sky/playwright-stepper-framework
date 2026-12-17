"""
actions/flow.py — actions that run other actions.

Everything here dispatches sub-steps through the ActionFactory it was
constructed with: loop over a collection, log in if not already, walk
paginated results, fan out across browser contexts, call another workflow.

These are the only actions that take an `action_factory` at construction, which
is why the registry builds them by hand in factory.py rather than with a bare
constructor call.

Retry, continue_on_failure and healing are NOT here — those belong to
StepRunner. Sub-step dispatch is; it goes through SubStepRunnerMixin, which may
pass behaviour=None, so every _execute below keeps its default.
"""

from __future__ import annotations
import asyncio
import logging
from pathlib import Path

from stepper.engine.interfaces import (
    ActionStrategy, StepConfig, StepResult, ExecutionContext,
)
from stepper.engine.utils import dict_to_step_config as _dict_to_step_config
from stepper.engine.runner.when_eval import GuardFailure, guard_result
from stepper.engine.actions.sub_step_mixin import SubStepRunnerMixin
from stepper.engine.params import Param
from stepper.engine.session import SessionSet

logger = logging.getLogger(__name__)


class ForEachItemAction(SubStepRunnerMixin, ActionStrategy):
    """
    Iterate over collected item URLs and run sub-steps on each.
    Template variables: {{item_url}}, {{book_url}} (compat), {{index}}
    Metadata (dict items): {{item.<key>}} for any key in the item dict

    **The step fails when its sub-steps do.** It used to return passed
    unconditionally — catching every per-item exception, logging it, taking an
    error screenshot, and discarding the results list `_run_sub_steps` returns.
    Two items whose sub-step could not even be constructed gave `status
    'passed'` with an empty error: a screenshot *of the error*, then a green
    step. `stop_on_failure` stays False, because a bad item should not abandon
    the rest of the collection — continuing past a failure is not the same as
    reporting it passed.
    """
    action_name   = "for_each_item"
    params = (
        Param("steps", "steps", required=True,
              doc="Steps run once per collected item; {{item}} is the item."),
    )
    example = {"action": "for_each_item", "description": "Open each book",
               "extra": {"steps": [{"action": "navigate", "description": "Open the book",
                                    "url": "{{item}}"}]}}
    domain        = "web"
    sub_step_keys = ("steps",)

    def __init__(self, action_factory, screenshots_dir: Path = Path("artifacts/screenshots"),
                 conditions=None):
        self._factory = action_factory
        self._screenshots_dir = screenshots_dir
        # Sub-steps get the same `when` vocabulary as top-level steps, so a
        # domain condition works inside for_each as well as outside it.
        self._conditions = conditions

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        # Prefer typed context field; fall back to legacy page attribute
        items = (
            context.collected_items
            or getattr(page, "_collected_items", [])
            or getattr(page, "_collected_books", [])
        )
        sub_steps_raw = step.extra.get("steps", [])

        if not items:
            # Not a failure — "for each of nothing" is a legitimate no-op, and
            # making it fail would break any flow whose collection can be empty.
            # But it is worth saying out loud, because an empty collection is
            # usually an upstream collect step that found nothing.
            logger.warning("for_each_item: no items collected — no sub-step ran")

        failures: list[str] = []

        for idx, item in enumerate(items):
            if isinstance(item, dict):
                item_url = (
                    item.get("url")
                    or item.get("href")
                    or item.get("link")
                    or ""
                )
            else:
                item_url = item

            subs = {
                "item_url": str(item_url),
                "book_url": str(item_url),  # backward compatibility
                "index": str(idx + 1),
            }
            if isinstance(item, dict):
                for key, val in item.items():
                    subs[f"item.{key}"] = val

            try:
                results = await self._run_sub_steps(
                    sub_steps_raw, page, resolver, context,
                    substitutions=subs,
                    stop_on_failure=False,
                    behaviour=behaviour,
                )
            except Exception as e:
                logger.error(f"ForEach item {idx+1}: {e}")
                failures.append(f"item {idx+1}: {e}")
                await self._error_screenshot(page, idx)
                continue

            # stop_on_failure stays False — a bad item should not abandon the
            # rest of the collection. Continuing past it is not the same as
            # reporting it passed, which is what dropping `results` did.
            for r in results:
                if r.status == "failed":
                    what = r.step.action or "sub-step"
                    failures.append(f"item {idx+1}: {what} — {r.error or 'failed'}")

        if failures:
            shown = failures[:10]
            more  = len(failures) - len(shown)
            detail = "\n  ".join(shown) + (f"\n  … and {more} more" if more else "")
            return StepResult(
                step=step, status="failed",
                error=f"for_each_item: {len(failures)} sub-step failure(s) "
                      f"across {len(items)} item(s):\n  {detail}",
            )

        return StepResult(step=step, status="passed")

    async def _error_screenshot(self, page, idx: int) -> None:
        """
        Best-effort. A screenshot that itself fails must not replace the error
        it was taken to record — that swap is how the original exception used
        to disappear.
        """
        try:
            await page.screenshot(
                path=str(self._screenshots_dir / f"error_book_{idx+1}.png")
            )
        except Exception as e:
            logger.warning("ForEach item %d: error screenshot failed: %s", idx + 1, e)


class EnsureLoginAction(SubStepRunnerMixin, ActionStrategy):
    """
    Ensure the user is logged in before continuing.

    Expected step.extra:
      login_steps: list[dict]   # steps to perform login if needed
      check_url: str            # url to navigate for login check (optional)
      login_url_fragment: str   # substring indicating login page (optional)
      logged_in_selector: str   # selector to confirm logged-in state (optional)
    """
    action_name   = "ensure_login"
    params = (
        Param("login_steps", "steps", required=True, doc="Steps that log in."),
        Param("check_url", "url", doc="Visit this first to see whether already logged in."),
        Param("login_url_fragment", "text", default="/account/login",
              doc="A URL containing this means not logged in."),
        Param("logged_in_selector", "selector", doc="Present only when logged in."),
        Param("form_ready_selector", "selector",
              doc="Wait for this before running login_steps."),
    )
    establishes_session = True
    domain        = "web"
    sub_step_keys = ("login_steps",)

    def __init__(self, action_factory, conditions=None):
        self._factory = action_factory
        self._conditions = conditions

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        login_steps = step.extra.get("login_steps", [])
        check_url = step.extra.get("check_url")
        login_url_fragment = step.extra.get("login_url_fragment", "/account/login")
        logged_in_selector = step.extra.get("logged_in_selector")

        if check_url:
            try:
                await page.goto(check_url, wait_until="networkidle", timeout=30_000)
            except Exception as e:
                logger.warning(
                    "ensure_login: protected page networkidle navigation failed (%s), retrying domcontentloaded",
                    e,
                )
                await page.goto(check_url, wait_until="domcontentloaded", timeout=30_000)

        if login_url_fragment and login_url_fragment in page.url:
            logged_in = False
        elif logged_in_selector:
            try:
                logged_in = await page.locator(logged_in_selector).count() > 0
            except Exception:
                logged_in = False
        else:
            logged_in = False

        if logged_in:
            logger.info("✓ ensure_login: already logged in")
            return StepResult(step=step, status="passed")

        if not login_steps:
            return StepResult(
                step=step,
                status="failed",
                error="ensure_login: missing extra.login_steps",
            )

        logger.info("→ ensure_login: running login steps")
        # Wait for the login form to be ready before filling credentials
        ready_selector = step.extra.get("form_ready_selector")
        if ready_selector:
            try:
                await page.wait_for_selector(ready_selector, state="visible", timeout=10_000)
            except Exception as exc:
                logger.debug("Login form readiness check failed (%s)", type(exc).__name__)

        try:
            results = await self._run_sub_steps(
                login_steps, page, resolver, context,
                stop_on_failure=True,
                behaviour=behaviour,
            )
        except Exception as e:
            logger.error("ensure_login step failed: %s", e)
            return StepResult(step=step, status="failed", error=str(e))

        for result in results:
            if result.status != "passed":
                detail = f": {result.error}" if isinstance(result, GuardFailure) else ""
                return StepResult(
                    step=step,
                    status="failed",
                    error=(f"ensure_login: step '{result.step.description or result.step.action}' "
                           f"{result.status}{detail}"),
                )

        if check_url:
            await page.goto(check_url, wait_until="domcontentloaded", timeout=30_000)

        return StepResult(step=step, status="passed")


class PaginateAction(ActionStrategy):
    """
    Paginate through results and extract data from each page.
    
    Uses ExtractDataAction internally to extract data from each page.
    Accumulates all results and stores in context.
    
    Step config expected:
        action: "paginate"
        extra:
            extract_config:  # passed to ExtractDataAction
                selector: "CSS selector"
                attrs: ["href"]
            next_button_selector: "CSS selector for next button"  (optional)
            next_url_pattern: "/search?page={{page_num}}"  (optional — template-based)
            max_pages: 5  (optional)
            max_items: 50  (optional)
    
    Stores result in context["paginated_data"] = [accumulated values]
    """
    action_name = "paginate"
    params = (
        Param("extract_config", "object", required=True,
              doc="extract_data's params for each page; must include selector."),
        Param("next_button_selector", "selector", doc="The next-page button."),
        Param("next_url_pattern", "text", doc="A URL with {page} for the next page."),
        Param("max_pages", "int", default=10, doc="Stop after this many pages."),
        Param("max_items", "int", default=1000, doc="Stop after this many items."),
    )
    domain      = "web"

    def __init__(self, action_factory):
        self._factory = action_factory

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        try:
            extract_config = step.extra.get("extract_config")
            if not extract_config or "selector" not in extract_config:
                return StepResult(
                    step=step,
                    status="failed",
                    error="Missing required field: extra.extract_config.selector"
                )
            
            next_button_selector = step.extra.get("next_button_selector")
            next_url_pattern = step.extra.get("next_url_pattern")
            max_pages = step.extra.get("max_pages", 10)
            max_items = step.extra.get("max_items", 1000)
            
            if not next_button_selector and not next_url_pattern:
                return StepResult(
                    step=step,
                    status="failed",
                    error="Must provide either next_button_selector or next_url_pattern"
                )
            
            accumulated: list = []
            page_num = 1
            
            while len(accumulated) < max_items and page_num <= max_pages:
                # Extract data from current page
                extract_step = StepConfig(
                    action="extract_data",
                    description=f"Extract page {page_num}",
                    extra={
                        **extract_config,
                        "limit": min(extract_config.get("limit", max_items), 
                                    max_items - len(accumulated))
                    }
                )
                
                action = self._factory.create("extract_data")
                extract_result = await action.execute(
                    page, extract_step, resolver, context, behaviour
                )
                
                if extract_result.status == "passed" and context.extracted_data:
                    accumulated.extend(context.extracted_data)
                    logger.info(f"  page {page_num}: +{len(context.extracted_data)} items")
                
                if len(accumulated) >= max_items:
                    break
                
                # Navigate to next page
                has_next = False
                
                if next_url_pattern:
                    # URL-based pagination
                    page_num += 1
                    next_url = next_url_pattern.replace("{{page_num}}", str(page_num))
                    current_url = page.url
                    next_full_url = next_url if next_url.startswith("http") else \
                                   current_url.rsplit("/", 1)[0] + next_url
                    try:
                        await page.goto(next_full_url, wait_until="domcontentloaded", timeout=15_000)
                        has_next = True
                    except Exception as e:
                        logger.debug(f"  no more pages (URL): {e}")
                        has_next = False
                
                elif next_button_selector:
                    # Button-based pagination
                    try:
                        next_btn = page.locator(next_button_selector)
                        is_enabled = await next_btn.is_enabled()
                        is_visible = await next_btn.is_visible()
                        
                        if is_enabled and is_visible:
                            await next_btn.click()
                            await page.wait_for_load_state("domcontentloaded", timeout=15_000)
                            page_num += 1
                            has_next = True
                        else:
                            logger.debug("  next button disabled or hidden")
                    except Exception as e:
                        logger.debug(f"  no more pages (button): {e}")
                
                if not has_next:
                    break
            
            context.paginated_data = accumulated
            logger.info(f"✓ paginate: {len(accumulated)} items across {page_num} page(s)")
            
            return StepResult(
                step=step,
                status="passed",
            )
        
        except Exception as e:
            return StepResult(
                step=step,
                status="failed",
                error=f"paginate: {str(e)}"
            )


class _ParallelChildSessions(SessionSet):
    """Use the worker's tab for web guards and borrow the other run sessions."""

    def __init__(self, tab, sessions: SessionSet):
        super().__init__()
        self._tab = tab
        self._sessions = sessions

    async def get(self, domain: str | None):
        if domain == "web":
            return self._tab
        return await self._sessions.get(domain)


class ParallelAction(SubStepRunnerMixin, ActionStrategy):
    """
    Run multiple read-only sub-steps concurrently.

    Modes (extra.mode):
      "tabs"             — one new page per sub-step, shared browser context
                           (same session, fastest, default). Each tab opens
                           blank: a sub-step that reads a page names its url.
      "isolated_browser" — one new browser instance per sub-step, each loads
                           storage_state.json for auth (full isolation)

    Safety gate: ALL sub-steps must be read_only=True actions.
    If any sub-step is a write action, the whole parallel step fails immediately
    without executing anything.

    JSON usage:
      {
        "action": "parallel",
        "extra": {
          "mode": "tabs",
          "steps": [
            { "action": "screenshot", "name": "page_a" },
            { "action": "extract_data", "selector": "h1", "attrs": ["innerText"] }
          ]
        }
      }

    Results: the parallel step fails if any child fails. A child skipped
    because its guard is false does not count as a failure.
    """
    action_name   = "parallel"
    params = (
        Param("steps", "steps", required=True, doc="Read-only steps to run at once."),
        Param("mode", "text", default="tabs", enum=("tabs", "isolated_browser"),
              doc="One tab per step, or one browser per step."),
    )
    MODES         = ("tabs", "isolated_browser")
    domain        = "web"
    read_only     = True   # parallel itself is read-only (enforces it on children)
    sub_step_keys = ("steps",)
    sub_steps_read_only = True

    def __init__(self, action_factory, browser_launcher=None, conditions=None):
        self._factory = action_factory
        self._launcher = browser_launcher
        self._conditions = conditions

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        sub_steps_raw = step.extra.get("steps", [])
        mode          = step.extra.get("mode", "tabs")

        if mode not in self.MODES:
            # A typo ("isolated", "tab") used to fall through to tabs mode, so the
            # step ran — with less isolation than its author asked for — and
            # passed. A mode that does not exist is a malformed step.
            return StepResult(step=step, status="failed",
                              error=f"parallel: extra.mode must be one of "
                                    f"{', '.join(self.MODES)}; got {mode!r}")

        if not sub_steps_raw:
            # A step that cannot run as written is malformed, and a malformed
            # step is `failed` — the same rule `scroll_to` follows when no
            # element is named. `skipped` is reserved for a step deliberately
            # not run (a false `when:`), and sits outside the exit code.
            return StepResult(step=step, status="failed",
                              error="parallel: no sub-steps defined")

        sub_steps = [_dict_to_step_config(s) for s in sub_steps_raw]

        # ── Safety gates — refuse write actions, and foreign domains ─────────
        write_actions = []
        foreign = []
        for s in sub_steps:
            try:
                action = self._factory.create(s.action)
                if self.sub_steps_read_only and not action.read_only:
                    write_actions.append(s.action)
                # Both modes hand each sub-step a browser page — a new tab, or a
                # page in an isolated browser. A sub-step from another domain
                # has no use for one, and `tabs` mode would reach for
                # page.context on a session that has none. Refuse the whole
                # step, as the write-action gate above already does, rather
                # than doing part of a parallel block and reporting success.
                if action.domain not in (self.domain, None):
                    foreign.append(f"{s.action} (domain={action.domain})")
            except ValueError:
                write_actions.append(f"{s.action} (unknown)")

        if write_actions:
            return StepResult(
                step=step, status="failed",
                error=(
                    f"parallel: write actions not allowed in parallel mode: "
                    f"{write_actions}. Only read_only=True actions are permitted."
                )
            )

        if foreign:
            return StepResult(
                step=step, status="failed",
                error=(
                    f"parallel: sub-steps must be {self.domain} actions, got "
                    f"{foreign}. Move them out of the parallel block, or run "
                    f"them before it."
                )
            )

        # ── Execute in parallel ───────────────────────────────────────────────
        try:
            if mode == "isolated_browser":
                if self._launcher is None:
                    return StepResult(
                        step=step, status="failed",
                        error="parallel isolated_browser mode requires a browser_launcher — none was injected",
                    )
                results = await self._run_isolated_browsers(sub_steps, resolver, context, behaviour)
            else:
                results = await self._run_tabs(page, sub_steps, resolver, context, behaviour)
        except Exception as e:
            logger.error(f"parallel execution error: {e}")
            return StepResult(step=step, status="failed", error=str(e))

        # ── Aggregate results ─────────────────────────────────────────────────
        failures = [r for r in results if r.status == "failed"]
        if failures:
            errors = "; ".join(r.error for r in failures if r.error)
            return StepResult(step=step, status="failed", error=errors)

        skipped = sum(result.status == "skipped" for result in results)
        logger.info("parallel: %d sub-steps, %d skipped (%s)", len(results), skipped, mode)
        return StepResult(step=step, status="passed")

    async def _guard_child(self, sub_step: StepConfig, tab, context: ExecutionContext):
        if not sub_step.has_when:
            return None
        sessions = _ParallelChildSessions(tab, self._sessions) if self._sessions is not None else tab
        return await guard_result(sub_step, context, sessions, self._conditions)

    async def _run_tabs(self, page, sub_steps: list[StepConfig],
                        resolver, context: ExecutionContext,
                        behaviour=None) -> list[StepResult]:
        """Spawn one new tab per sub-step in the same browser context."""
        browser_context = page.context

        async def run_one(sub_step: StepConfig) -> StepResult:
            tab = await browser_context.new_page()
            try:
                blocked = await self._guard_child(sub_step, tab, context)
                if blocked is not None:
                    return blocked
                action = self._factory.create(sub_step.action)
                # The gate above allows only this domain or a session-agnostic
                # action; the latter is handed None like everywhere else.
                target = tab if action.domain is not None else None
                return await action.execute(target, sub_step, resolver, context, behaviour)
            except Exception as e:
                return StepResult(step=sub_step, status="failed", error=str(e))
            finally:
                await tab.close()

        return list(await asyncio.gather(*[run_one(s) for s in sub_steps]))

    async def _run_isolated_browsers(self, sub_steps: list[StepConfig],
                                     resolver, context: ExecutionContext,
                                     behaviour=None) -> list[StepResult]:
        """Spawn one isolated browser per sub-step via the injected IBrowserLauncher."""
        async def run_one(sub_step: StepConfig) -> StepResult:
            handle, tab = await self._launcher.create_page()
            try:
                blocked = await self._guard_child(sub_step, tab, context)
                if blocked is not None:
                    return blocked
                action = self._factory.create(sub_step.action)
                return await action.execute(tab, sub_step, resolver, context, behaviour)
            except Exception as e:
                return StepResult(step=sub_step, status="failed", error=str(e))
            finally:
                await self._launcher.release(handle)

        return list(await asyncio.gather(*[run_one(s) for s in sub_steps]))
