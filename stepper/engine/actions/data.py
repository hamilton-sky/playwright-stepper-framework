"""
actions/data.py — get structured data in and out of a run.

extract_data scrapes rows off the page into the context; paginate does it
across pages; load_test_data reads rows from disk into it. Both deal in lists of dicts, which is what for_each_item
and the data-driven runner consume.
"""

from __future__ import annotations
import asyncio
import json
import logging
from pathlib import Path

from stepper.engine.interfaces import (
    ActionStrategy, StepConfig, StepResult, ExecutionContext,
)
from stepper.engine.actions._common import _fetch_attr
from stepper.engine.params import Param

logger = logging.getLogger(__name__)


class ExtractDataAction(ActionStrategy):
    """
    Extract data from DOM elements on the current page.
    
    Returns a list of extracted values (text, URLs, attributes) that can be
    used by follow-up actions like PaginateAction or for_each_item.
    
    Step config expected:
        action: "extract_data"
        extra:
            selector: "CSS selector"  (required)
            attrs: ["href", "innerText"]  (optional — default: ["innerText"])
            limit: 100  (optional — max items to extract)
    
    Stores result in context["extracted_data"] = [list of values]
    """
    action_name = "extract_data"
    params = (
        Param("selector", "selector", required=True, doc="The elements to read."),
        Param("attrs", "text_list", default=["innerText"],
              doc="What to read from each element: innerText, href, or any attribute."),
        Param("limit", "int", default=1000, doc="At most this many items."),
        Param("wait_for_state", "text", default="visible",
              enum=("attached", "detached", "visible", "hidden"),
              doc="The state to wait for before reading."),
        Param("context_key", "context_key", default="extracted_data",
              doc="Where the list is stored."),
        Param("url_prefix", "text", default="", doc="Prefixed to every value read."),
        Param("dedupe", "bool", default=False, doc="Drop repeated values."),
        Param("allow_empty", "bool", default=False,
              doc="Pass with an empty list when nothing matches."),
    )
    example = {"action": "extract_data", "description": "Collect the product names",
               "extra": {"selector": ".inventory_item_name", "context_key": "names"}}
    domain      = "web"
    read_only   = True

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        try:
            selector = step.extra.get("selector")
            if not selector:
                return StepResult(
                    step=step,
                    status="failed",
                    error="Missing required field: extra.selector"
                )
            
            attrs = step.extra.get("attrs", ["innerText"])
            limit = step.extra.get("limit", 1000)
            wait_state = step.extra.get("wait_for_state", "visible")
            context_key = step.extra.get("context_key", "extracted_data")
            url_prefix = step.extra.get("url_prefix", "")
            dedupe = bool(step.extra.get("dedupe", False))
            allow_empty = step.extra.get("allow_empty", False)
            
            # Wait for selector to be present
            try:
                await page.wait_for_selector(selector, timeout=10_000, state=wait_state)
            except Exception as e:
                if allow_empty:
                    # Store empty result in typed context field
                    if context_key in ("collected_items", "collected_books"):
                        context.collected_items = []
                    else:
                        context.extracted_data = []
                    logger.info(f"✓ extract_data: 0 items (allow_empty) from '{selector}'")
                    return StepResult(step=step, status="passed")
                raise e
            
            # Query all matching elements
            locators = await page.locator(selector).all()
            extracted: list = []
            
            async def _fetch_element(loc):
                if len(attrs) == 1:
                    return await _fetch_attr(loc, attrs[0])
                values = await asyncio.gather(*[_fetch_attr(loc, attr) for attr in attrs])
                return dict(zip(attrs, values))

            extracted = list(await asyncio.gather(
                *[_fetch_element(loc) for loc in locators[:limit]]
            ))
            
            # Apply URL prefix if needed (converts relative hrefs to absolute URLs)
            if url_prefix:
                base = url_prefix.rstrip("/")
                extracted = [
                    base + v if isinstance(v, str) and v.startswith("/") else v
                    for v in extracted
                ]

            # Optional de-duplication (for scalar lists like hrefs)
            if dedupe and extracted and all(isinstance(v, str) for v in extracted):
                seen = set()
                deduped: list[str] = []
                for v in extracted:
                    if v in seen:
                        continue
                    seen.add(v)
                    deduped.append(v)
                if len(deduped) != len(extracted):
                    logger.info(
                        f"extract_data: deduped {len(extracted)} -> {len(deduped)} items"
                    )
                extracted = deduped

            # Store in context — route to the typed field matching context_key
            if context_key in ("collected_items", "collected_books"):
                context.collected_items = extracted
            else:
                context.extracted_data = extracted

            logger.info(f"✓ extract_data: {len(extracted)} items from '{selector}'")
            return StepResult(
                step=step,
                status="passed",
                
            )
        
        except Exception as e:
            return StepResult(
                step=step,
                status="failed",
                error=f"extract_data: {str(e)}"
            )


class LoadTestDataAction(ActionStrategy):
    """
    Load a JSON array from disk into context.collected_items.

    Expected step.extra:
      path: str   # path to a JSON file containing a list of dicts
    """
    action_name = "load_test_data"
    params = (
        Param("path", "path", required=True, doc="A JSON file of test data."),
    )
    example = {"action": "load_test_data", "description": "Load the users",
               "extra": {"path": "data/users.json"}}
    domain      = None  # session-agnostic

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        path_str = (step.extra or {}).get("path")
        if not path_str:
            return StepResult(step=step, status="failed",
                              error="load_test_data: missing extra.path")

        path = Path(path_str)
        if not path.is_absolute():
            logger.warning(
                "load_test_data: resolving relative path '%s' from cwd %s",
                path_str, Path.cwd()
            )
            path = (Path.cwd() / path).resolve()

        if not path.exists():
            return StepResult(step=step, status="failed",
                              error=f"load_test_data: file not found: {path}")

        with open(path, encoding="utf-8") as f:
            data = json.load(f)

        if not isinstance(data, list):
            return StepResult(step=step, status="failed",
                              error="load_test_data: expected a JSON array")

        context.collected_items = data
        logger.info("load_test_data: loaded %d rows from %s", len(data), path)
        return StepResult(step=step, status="passed")


def _short_reason(error, limit: int = 300) -> str:
    """One line of an extraction error, bounded so a report never carries a page."""
    text = " ".join(str(error or "no reason given").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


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

    A page whose extraction passes with no items ends the crawl and the step
    passes. A page whose extraction fails fails the step (since 0.2.0): the
    error names the page, and paginated_data keeps the items of the pages read
    before it. Set extract_config.allow_empty when the page after the last may
    have no matching elements at all.
    """
    action_name = "paginate"
    params = (
        Param("extract_config", "object", required=True,
              doc="extract_data's params for each page; must include selector."),
        Param("next_button_selector", "selector", doc="The next-page button."),
        Param("next_url_pattern", "text", doc="The next page's URL; {{page_num}} is replaced by its number."),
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
                
                if extract_result.status != "passed":
                    # A failed extraction is not an empty page: it fails the
                    # step. The pages read before it stay in paginated_data.
                    context.paginated_data = accumulated
                    reason = _short_reason(extract_result.error)
                    logger.warning(f"✗ paginate: extraction failed on page {page_num}: {reason}")
                    return StepResult(
                        step=step,
                        status="failed",
                        error=(f"paginate: extraction failed on page {page_num} "
                               f"after {page_num - 1} earlier page(s) and "
                               f"{len(accumulated)} item(s): {reason}"),
                    )

                batch = context.extracted_data or []
                if not batch:
                    # An extraction that passed with nothing is the end of the
                    # results (extract_config.allow_empty makes a missing
                    # selector one of these). Stop instead of crawling on.
                    logger.info(f"  page {page_num}: no items — end of results")
                    break
                accumulated.extend(batch)
                logger.info(f"  page {page_num}: +{len(batch)} items")
                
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
