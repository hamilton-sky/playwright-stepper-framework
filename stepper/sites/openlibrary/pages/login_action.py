"""
sites/openlibrary/pages/login_action.py — Stepper glue for OL login.

Wraps LoginPage POM interactions into the named behavior "ol_ensure_login".
No selectors live here — they belong to LoginPage.
No flow logic lives in the POM — it belongs here (check → navigate → fill → submit).

JSON usage:
  { "action": "ol_ensure_login" }
"""

from __future__ import annotations
import logging

from stepper.engine.browser.human_behaviour import HumanBehaviour
from stepper.engine.interfaces import StepConfig, StepResult, ExecutionContext
from stepper.engine.glue.base_page_module import PageModule
from stepper.engine.glue.glue_action import GlueAction

logger = logging.getLogger(__name__)


class OLLoginPage(PageModule):
    action_prefix = "ol"

    class OLEnsureLoginAction(GlueAction):
        """
        Ensure the browser session is authenticated with OpenLibrary.

        Behavior:
          1. Navigate to a protected page to detect whether a redirect occurs.
          2. Ask LoginPage.is_logged_in() — a positive selector check.
          3. If not logged in: open the login page, fill credentials, submit.

        All selectors are owned by LoginPage. Credentials come from Settings
        (env vars / config.yaml). JSON callers need only name the action.
        """
        action_name = "ol_ensure_login"
        params = ()
        establishes_session = True
        read_only   = True

        async def _execute(
            self, page, step: StepConfig,
            resolver, context: ExecutionContext,
            behaviour: HumanBehaviour | None = None,
        ) -> StepResult:
            try:
                from poms.openlibrary.config import load_settings
                from poms.openlibrary.pages.login_page import LoginPage

                settings   = load_settings()
                driver     = self._driver(page)
                login_page = self._build_pom(LoginPage, driver, settings.base_url,
                                             settings.delays, page=page, resolver=resolver, behaviour=behaviour)

                if await login_page.is_session_live():
                    logger.info("ol_ensure_login ✓ — session already active")
                    return StepResult(step=step, status="passed")

                if not settings.username or not settings.password:
                    return StepResult(
                        step=step, status="failed",
                        error=(
                            "Login required but OPENLIBRARY_USERNAME / "
                            "OPENLIBRARY_PASSWORD are not set."
                        ),
                    )

                logger.info("ol_ensure_login — session expired, logging in as %s", settings.username)

                # is_session_live() navigates to a protected page, which OpenLibrary
                # redirects to the login form. The browser is likely already on the
                # login page — avoid a second navigation and just wait for the form.
                if "/account/login" in driver.current_url:
                    logger.info("ol_ensure_login — already on login page, skipping open()")
                    await login_page.wait_for_ready()
                else:
                    await login_page.open()        # navigate + wait_for_ready

                if not await login_page.fill_username(settings.username):
                    return StepResult(
                        step=step, status="failed",
                        error="ol_ensure_login: fill_username() did not act — the selector "
                              "matched nothing, or the element was present but "
                              "not interactable",
                    )
                if not await login_page.fill_password(settings.password):
                    return StepResult(
                        step=step, status="failed",
                        error="ol_ensure_login: fill_password() did not act — the selector "
                              "matched nothing, or the element was present but "
                              "not interactable",
                    )
                if not await login_page.submit():
                    return StepResult(
                        step=step, status="failed",
                        error="ol_ensure_login: submit() did not act — the selector "
                              "matched nothing, or the element was present but "
                              "not interactable",
                    )

                if not await login_page.is_logged_in():
                    return StepResult(
                        step=step, status="failed",
                        error="ol_ensure_login: still not logged in after submit",
                    )

                logger.info("ol_ensure_login ✓ — authenticated")
                return StepResult(step=step, status="passed")

            except Exception as e:
                logger.error("ol_ensure_login failed: %s", e)
                return StepResult(step=step, status="failed", error=str(e))

    @classmethod
    def register(cls, registry) -> None:
        cls.register_actions(registry, cls.OLEnsureLoginAction())
