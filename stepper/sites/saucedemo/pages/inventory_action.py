"""
sites/saucedemo/pages/inventory_action.py — Stepper glue for SauceDemo inventory.

Exposes three actions:
  sd_collect_products — collect all product names, prices, and URLs into context
  sd_add_to_cart      — add one or more products by name; stores names in context
  sd_sort_products    — apply a sort option to the product list

No selectors here — they belong to InventoryPage.
No flow logic in the POM — it belongs here.

JSON usage:
  { "action": "sd_collect_products" }

  { "action": "sd_add_to_cart",
    "extra": { "products": ["Sauce Labs Backpack", "Sauce Labs Bike Light"] } }

  { "action": "sd_sort_products",
    "extra": { "sort": "lohi" } }
"""
from __future__ import annotations
import logging

from stepper.engine.browser.human_behaviour import HumanBehaviour
from stepper.engine.interfaces import StepConfig, StepResult, ExecutionContext
from stepper.engine.glue.base_page_module import PageModule
from stepper.engine.glue.glue_action import GlueAction
from stepper.engine.params import Param

logger = logging.getLogger(__name__)


class SDInventoryPage(PageModule):
    action_prefix = "sd"

    class SDCollectProductsAction(GlueAction):
        """
        Collect all visible products (name, price, URL) from the inventory page.
        Stores the list in context.extracted_data as dicts with keys
        "name", "price", "url".  Also writes the count to step output.

        JSON usage:
          { "action": "sd_collect_products" }
        """
        action_name = "sd_collect_products"
        params = (
            Param("filter", "object", default={},
                  doc="{price_min, price_max} — keep products in that price range."),
            Param("limit", "int", doc="At most this many products."),
        )
        example = {"action": "sd_collect_products", "description": "Collect cheap products",
                   "extra": {"filter": {"price_max": 20}, "limit": 2}}
        read_only   = True

        async def _execute(
            self, page, step: StepConfig,
            resolver, context: ExecutionContext,
            behaviour: HumanBehaviour | None = None,
        ) -> StepResult:
            try:
                from poms.saucedemo.config import load_settings
                from poms.saucedemo.pages.inventory_page import InventoryPage

                settings       = load_settings()
                driver         = self._driver(page)
                inventory_page = self._build_pom(
                    InventoryPage, driver, settings.base_url,
                    page=page, resolver=resolver, behaviour=behaviour,
                )

                products = await inventory_page.get_all_products()

                f = step.extra.get("filter", {})
                if "price_max" in f:
                    products = [p for p in products if p.price <= float(f["price_max"])]
                if "price_min" in f:
                    products = [p for p in products if p.price >= float(f["price_min"])]

                limit = step.extra.get("limit")
                if limit is not None:
                    products = products[: int(limit)]

                context.extracted_data = [
                    {"name": p.name, "price": p.price, "url": p.url}
                    for p in products
                ]
                logger.info("sd_collect_products ✓ — collected %d products", len(products))
                return StepResult(
                    step=step, status="passed",
                    output={"count": len(products), "products": context.extracted_data},
                )

            except Exception as e:
                logger.error("sd_collect_products failed: %s", e)
                return StepResult(step=step, status="failed", error=str(e))

    class SDAddToCartAction(GlueAction):
        """
        Navigate to the inventory page and add each named product to the cart.

        Products come from step.extra["products"] (list of exact product names).
        After adding, stores the names in context.collected_items so downstream
        steps (e.g. sd_checkout) can reference what was ordered.

        JSON usage:
          { "action": "sd_add_to_cart",
            "extra": { "products": ["Sauce Labs Backpack"] } }
        """
        action_name = "sd_add_to_cart"
        params = (
            Param("products", "text_list",
                  doc="Exact product names. Default: the products sd_collect_products stored."),
        )
        example = {"action": "sd_add_to_cart", "description": "Add the backpack",
                   "extra": {"products": ["Sauce Labs Backpack"]}}

        async def _execute(
            self, page, step: StepConfig,
            resolver, context: ExecutionContext, behaviour: HumanBehaviour | None = None,
        ) -> StepResult:
            try:
                from poms.saucedemo.config import load_settings
                from poms.saucedemo.pages.inventory_page import InventoryPage

                settings       = load_settings()
                driver         = self._driver(page)
                inventory_page = self._build_pom(
                    InventoryPage, driver, settings.base_url,
                    page=page, resolver=resolver, behaviour=behaviour,
                )

                products = step.extra.get("products") or [
                    item["name"] for item in (context.extracted_data or [])
                ]
                if not products:
                    return StepResult(
                        step=step, status="failed",
                        error="sd_add_to_cart: no products — set step.extra['products'] or run sd_collect_products first",
                    )

                added: list[str] = []
                failed: list[str] = []
                for name in products:
                    ok = await inventory_page.add_to_cart_by_name(name)
                    if ok:
                        added.append(name)
                    else:
                        failed.append(name)

                context.collected_items = added
                logger.info("sd_add_to_cart ✓ — added %d/%d products", len(added), len(products))

                if failed:
                    logger.warning("sd_add_to_cart — not found on page: %s", failed)
                    return StepResult(
                        step=step, status="failed",
                        error=f"sd_add_to_cart: products not found: {failed}",
                    )

                return StepResult(step=step, status="passed")

            except Exception as e:
                logger.error("sd_add_to_cart failed: %s", e)
                return StepResult(step=step, status="failed", error=str(e))

    class SDSortProductsAction(GlueAction):
        """
        Apply a sort option to the inventory product list.

        Sort values (pass as step.extra["sort"]):
          "az"   — Name (A to Z)
          "za"   — Name (Z to A)
          "lohi" — Price (low to high)
          "hilo" — Price (high to low)

        JSON usage:
          { "action": "sd_sort_products", "extra": { "sort": "lohi" } }
        """
        action_name = "sd_sort_products"
        params = (
            Param("sort", "text", default="az", enum=("az", "za", "lohi", "hilo"),
                  doc="Name A-Z, Z-A, price low-high, high-low."),
        )
        example = {"action": "sd_sort_products", "description": "Cheapest first",
                   "extra": {"sort": "lohi"}}
        read_only   = True

        async def _execute(
            self, page, step: StepConfig,
            resolver, context: ExecutionContext, behaviour: HumanBehaviour | None = None,
        ) -> StepResult:
            try:
                from poms.saucedemo.config import load_settings
                from poms.saucedemo.pages.inventory_page import InventoryPage

                settings       = load_settings()
                driver         = self._driver(page)
                inventory_page = self._build_pom(
                    InventoryPage, driver, settings.base_url,
                    page=page, resolver=resolver, behaviour=behaviour,
                )

                sort_option = step.extra.get("sort", InventoryPage.SORT_NAME_ASC)
                valid = (InventoryPage.SORT_NAME_ASC, InventoryPage.SORT_NAME_DESC,
                         InventoryPage.SORT_PRICE_ASC, InventoryPage.SORT_PRICE_DESC)
                if sort_option not in valid:
                    return StepResult(
                        step=step, status="failed",
                        error=f"sd_sort_products: unknown sort {sort_option!r} — "
                              f"expected one of {list(valid)}",
                    )

                if not await inventory_page.select_sort(sort_option):
                    return StepResult(
                        step=step, status="failed",
                        error=f"sd_sort_products: select_sort() did not act — the "
                              f"dropdown does not read {sort_option!r} afterwards",
                    )
                # The dropdown holding the option is not the fact; the list being
                # in that order is. A page that accepts the selection and never
                # re-sorts used to report passed here.
                if not await inventory_page.is_sorted_by(sort_option):
                    return StepResult(
                        step=step, status="failed",
                        error=f"sd_sort_products: the products are not in "
                              f"{sort_option!r} order after sorting",
                    )

                logger.info("sd_sort_products ✓ — products in '%s' order", sort_option)
                return StepResult(step=step, status="passed")

            except Exception as e:
                logger.error("sd_sort_products failed: %s", e)
                return StepResult(step=step, status="failed", error=str(e))

    @classmethod
    def register(cls, registry) -> None:
        cls.register_actions(
            registry,
            cls.SDCollectProductsAction(),
            cls.SDAddToCartAction(),
            cls.SDSortProductsAction(),
        )
