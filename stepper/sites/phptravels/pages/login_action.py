"""
sites/phptravels/pages/login_action.py — Stepper glue for phpTravels login.

Wraps LoginPage into the named behavior "pt_login".

JSON usage:
  { "action": "pt_login" }
  { "action": "pt_login", "extra": { "email": "user@example.com", "password": "secret" } }

Credentials come from PHPTRAVELS_EMAIL / PHPTRAVELS_PASSWORD env vars
or poms/phptravels/config.py defaults.
"""
from __future__ import annotations
import logging

from stepper.engine.browser.human_behaviour import HumanBehaviour
from stepper.engine.interfaces import StepConfig, StepResult, ExecutionContext
from stepper.engine.glue.base_page_module import PageModule
from stepper.engine.glue.glue_action import GlueAction
from stepper.engine.params import Param

logger = logging.getLogger(__name__)


class PTLoginPage(PageModule):
    action_prefix = "pt"

    class PTLoginAction(GlueAction):
        """
        Log in to phpTravels.

        Behavior:
          1. Check is_logged_in() — skip if already authenticated.
          2. Open login page, fill email + password, submit.
          3. Assert is_logged_in() — fail with clear message if login rejected.

        JSON usage:
          { "action": "pt_login" }
        """
        action_name = "pt_login"
        params = (
            Param("email", "text", doc="Default PHPTRAVELS_EMAIL."),
            Param("password", "text", doc="Default PHPTRAVELS_PASSWORD."),
        )
        example = {"action": "pt_login", "description": "Log in"}

        async def _execute(
            self, page, step: StepConfig,
            resolver, context: ExecutionContext,
            behaviour: HumanBehaviour | None = None,
        ) -> StepResult:
            try:
                from poms.phptravels.config import load_settings
                from poms.phptravels.pages.login_page import LoginPage

                settings   = load_settings()
                driver     = self._driver(page)
                login_page = self._build_pom(LoginPage, driver, settings.base_url,
                                             page=page, resolver=resolver, behaviour=behaviour)

                if await login_page.is_logged_in():
                    logger.info("pt_login ✓ — already authenticated")
                    return StepResult(step=step, status="passed")

                email    = step.extra.get("email")    or settings.email
                password = step.extra.get("password") or settings.password

                if not email or not password:
                    return StepResult(
                        step=step, status="failed",
                        error=(
                            "pt_login: no credentials — set PHPTRAVELS_EMAIL / "
                            "PHPTRAVELS_PASSWORD or pass via step.extra"
                        ),
                    )

                logger.info("pt_login — logging in as %s", email)
                await login_page.open()
                if not await login_page.fill_email(email):
                    return StepResult(
                        step=step, status="failed",
                        error="pt_login: fill_email() did not act — the selector "
                              "matched nothing, or the element was present but "
                              "not interactable",
                    )
                if not await login_page.fill_password(password):
                    return StepResult(
                        step=step, status="failed",
                        error="pt_login: fill_password() did not act — the selector "
                              "matched nothing, or the element was present but "
                              "not interactable",
                    )
                if not await login_page.submit():
                    return StepResult(
                        step=step, status="failed",
                        error="pt_login: submit() did not act — the selector "
                              "matched nothing, or the element was present but "
                              "not interactable",
                    )

                if not await login_page.is_logged_in():
                    error_msg = await login_page.get_error_message()
                    return StepResult(
                        step=step, status="failed",
                        error=f"pt_login: login failed — {error_msg or 'unknown error'}",
                    )

                logger.info("pt_login ✓ — authenticated as %s", email)
                return StepResult(step=step, status="passed")

            except Exception as e:
                logger.error("pt_login failed: %s", e)
                return StepResult(step=step, status="failed", error=str(e))

    @classmethod
    def register(cls, registry) -> None:
        cls.register_actions(registry, cls.PTLoginAction())
