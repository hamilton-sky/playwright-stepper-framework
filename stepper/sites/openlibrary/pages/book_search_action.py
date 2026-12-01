"""
sites/openlibrary/pages/book_search_action.py — Stepper action module for OL search.

Wires BookSearchPage into the Stepper ActionRegistry.
This file is Stepper glue — it imports from both:
  - stepper/engine/ (framework interfaces)
  - poms/openlibrary/ (the page objects)

Dependency direction: stepper.sites → stepper.engine  (correct)
                      stepper.sites → poms           (correct — glue depends on POM)
"""

from __future__ import annotations
import logging

from stepper.engine.browser.human_behaviour import HumanBehaviour
from stepper.engine.interfaces import StepConfig, StepResult, ExecutionContext
from stepper.engine.glue.base_page_module import PageModule
from stepper.engine.glue.glue_action import GlueAction
from stepper.engine.params import Param

logger = logging.getLogger(__name__)


class OLBookSearchPage(PageModule):
    action_prefix = "ol"

    #: `collect_items` is the action's original, pre-convention name. The
    #: action is registered as `ol_collect_books`, which every shipped workflow
    #: uses, and `collect_items` stays bound to it as a permanent alias: the AI
    #: planner taught it for a long time, so generated and stored workflows
    #: still say it. The exemption is declared here rather than left as an
    #: unexplained hole in the rule. See .claude/rules/glue-layer.md.
    unprefixed_actions = frozenset({"collect_items"})

    class OLCollectBooksAction(GlueAction):
        """
        Collect book URLs from OpenLibrary search results.
        Navigates to the search page, submits the query, filters by max
        publication year, and paginates automatically via BookSearchPage (POM).

        Registered as 'ol_collect_books', with 'collect_items' as a permanent
        alias for older workflows.
        Uses BookSearchPage so all selector/delay/retry knowledge stays in the POM,
        not duplicated in this glue layer.

        JSON usage:
          { "action": "ol_collect_books",
            "extra": { "query": "Dune", "filter": { "year_max": 1980 }, "limit": 5 } }
        """
        action_name = "ol_collect_books"
        params = (
            Param("query", "text", required=True, doc="The search query."),
            Param("filter", "object", default={},
                  doc="Filters on the results: {year_max: 1999} keeps books published by then."),
            Param("limit", "int", default=5, doc="At most this many books."),
        )
        example = {"action": "ol_collect_books", "description": "Find Dune books",
                   "extra": {"query": "dune", "limit": 3}}
        read_only   = True

        async def _execute(
            self, page, step: StepConfig,
            resolver, context: ExecutionContext,
            behaviour: HumanBehaviour | None = None,
        ) -> StepResult:
            try:
                from poms.openlibrary.config import load_settings
                from poms.openlibrary.pages.book_search_page import BookSearchPage

                settings    = load_settings()
                driver      = self._driver(page)
                search_page = self._build_pom(BookSearchPage, driver, settings.base_url,
                                             settings.delays, page=page, resolver=resolver, behaviour=behaviour)

                query    = step.extra.get("query", "")
                max_year = step.extra.get("filter", {}).get("year_max", 9999)
                limit    = step.extra.get("limit", 5)

                await search_page.open()
                await search_page.search(query)
                urls = await search_page.collect_books_under_year(max_year=max_year, limit=limit)

                context.collected_items = urls
                logger.info(f"ol_collect_books → {len(urls)} books")
                return StepResult(step=step, status="passed", output={"items": urls})

            except Exception as e:
                logger.error(f"ol_collect_books failed: {e}")
                return StepResult(step=step, status="failed", error=str(e))

    @classmethod
    def register(cls, registry) -> None:
        action, = cls.register_actions(registry, cls.OLCollectBooksAction())
        # The pre-convention name, kept for workflows that still use it.
        registry.alias("collect_items", action.action_name)
