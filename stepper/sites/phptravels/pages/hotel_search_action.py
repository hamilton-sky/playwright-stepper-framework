"""
sites/phptravels/pages/hotel_search_action.py — Stepper glue for phpTravels hotel search.

Wraps HomePage into the named behavior "pt_search_hotels".

JSON usage:
  {
    "action": "pt_search_hotels",
    "extra": {
      "destination": "Dubai",
      "checkin":     "25-05-2026",
      "checkout":    "27-05-2026",
      "adults":      "2"
    }
  }

All params are required except "adults" (defaults to "2").
After this step the browser is on the hotel results page.
"""
from __future__ import annotations
import logging

from stepper.engine.browser.human_behaviour import HumanBehaviour
from stepper.engine.interfaces import StepConfig, StepResult, ExecutionContext
from stepper.engine.glue.base_page_module import PageModule
from stepper.engine.glue.glue_action import GlueAction
from stepper.engine.params import Param

logger = logging.getLogger(__name__)


class PTHotelSearchPage(PageModule):
    action_prefix = "pt"

    class PTSearchHotelsAction(GlueAction):
        """
        Search phpTravels for hotels, leaving the browser on the results page.

        Opens the home page, selects the Hotels tab, fills the search form and
        submits it.

        Required extra keys: destination, checkin, checkout.
        Optional extra keys: adults (default "2").

        JSON usage:
          { "action": "pt_search_hotels", "extra": { "destination": "Dubai",
            "checkin": "25-05-2026", "checkout": "27-05-2026" } }
        """
        action_name = "pt_search_hotels"
        params = (
            Param("destination", "text", required=True, doc="City or hotel to search."),
            Param("checkin", "text", default="", doc="Check-in date."),
            Param("checkout", "text", default="", doc="Check-out date."),
            Param("adults", "int", default="2", doc="Number of adults."),
        )
        example = {"action": "pt_search_hotels", "description": "Search Dubai hotels",
                   "extra": {"destination": "Dubai"}}

        async def _execute(
            self, page, step: StepConfig,
            resolver, context: ExecutionContext,
            behaviour: HumanBehaviour | None = None,
        ) -> StepResult:
            try:
                from poms.phptravels.config import load_settings
                from poms.phptravels.pages.home_page import HomePage

                settings = load_settings()
                driver   = self._driver(page)
                home     = self._build_pom(HomePage, driver, settings.base_url,
                                           page=page, resolver=resolver, behaviour=behaviour)

                destination = step.extra.get("destination", "")
                checkin     = step.extra.get("checkin", "")
                checkout    = step.extra.get("checkout", "")
                adults      = str(step.extra.get("adults", "2"))

                if not destination or not checkin or not checkout:
                    return StepResult(
                        step=step, status="failed",
                        error="pt_search_hotels: extra.destination, checkin, and checkout are required",
                    )

                logger.info(
                    "pt_search_hotels — destination=%r checkin=%s checkout=%s adults=%s",
                    destination, checkin, checkout, adults,
                )

                await home.open()
                if not await home.select_hotels_tab():
                    return StepResult(
                        step=step, status="failed",
                        error="pt_search_hotels: select_hotels_tab() did not act — the selector "
                              "matched nothing, or the element was present but "
                              "not interactable",
                    )
                if not await home.fill_hotel_destination(destination):
                    return StepResult(
                        step=step, status="failed",
                        error="pt_search_hotels: fill_hotel_destination() did not act — the selector "
                              "matched nothing, or the element was present but "
                              "not interactable",
                    )
                if not await home.select_first_hotel_suggestion():
                    return StepResult(
                        step=step, status="failed",
                        error="pt_search_hotels: select_first_hotel_suggestion() did not act — the selector "
                              "matched nothing, or the element was present but "
                              "not interactable",
                    )
                if not await home.fill_hotel_checkin(checkin):
                    return StepResult(
                        step=step, status="failed",
                        error="pt_search_hotels: fill_hotel_checkin() did not act — the selector "
                              "matched nothing, or the element was present but "
                              "not interactable",
                    )
                if not await home.fill_hotel_checkout(checkout):
                    return StepResult(
                        step=step, status="failed",
                        error="pt_search_hotels: fill_hotel_checkout() did not act — the selector "
                              "matched nothing, or the element was present but "
                              "not interactable",
                    )
                await home.fill_hotel_adults(adults)
                if not await home.submit_hotel_search():
                    return StepResult(
                        step=step, status="failed",
                        error="pt_search_hotels: submit_hotel_search() did not act — the selector "
                              "matched nothing, or the element was present but "
                              "not interactable",
                    )

                logger.info("pt_search_hotels ✓ — on results page")
                return StepResult(step=step, status="passed")

            except Exception as e:
                logger.error("pt_search_hotels failed: %s", e)
                return StepResult(step=step, status="failed", error=str(e))

    @classmethod
    def register(cls, registry) -> None:
        cls.register_actions(registry, cls.PTSearchHotelsAction())
