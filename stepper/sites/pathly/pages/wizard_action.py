"""
sites/pathly/pages/wizard_action.py — Stepper glue for the Pathly FlowWizard.

JSON usage:
  { "action": "pathly_open_wizard" }
  { "action": "pathly_wizard_select_template", "extra": { "template_id": "standard-pipeline" } }
  { "action": "pathly_wizard_set_name",        "extra": { "name": "my-flow" } }
  { "action": "pathly_wizard_next" }
  { "action": "pathly_wizard_save" }
"""
from __future__ import annotations
import logging

from stepper.engine.interfaces import StepConfig, StepResult, ExecutionContext
from stepper.engine.glue.base_page_module import PageModule
from stepper.engine.glue.glue_action import GlueAction
from stepper.engine.params import Param

logger = logging.getLogger(__name__)


class PathlyWizard(PageModule):
    action_prefix = "pathly"

    class PathlyOpenWizardAction(GlueAction):
        """Open the FlowWizard from the sidebar."""

        action_name = "pathly_open_wizard"
        params = ()

        async def _execute(
            self, page, step: StepConfig,
            resolver, context: ExecutionContext, behaviour=None,
        ) -> StepResult:
            try:
                from poms.pathly.pages.wizard_page import WizardPage

                driver = self._driver(page)
                wizard = self._build_pom(
                    WizardPage, driver, "electron://pathly-wizard",
                    page=page, resolver=resolver, behaviour=behaviour,
                )
                if not await wizard.open_wizard():
                    return StepResult(
                        step=step, status="failed",
                        error="pathly_open_wizard: the element did not resolve on the "
                              "attached page — wrong screen, or the "
                              "data-testid is missing from Pathly Studio",
                    )
                return StepResult(step=step, status="passed")
            except Exception as e:
                logger.error("pathly_open_wizard failed: %s", e)
                return StepResult(step=step, status="failed", error=str(e))

    class PathlyWizardSelectTemplateAction(GlueAction):
        """Choose a template tile in the wizard."""

        action_name = "pathly_wizard_select_template"
        params = (Param("template_id", "text", required=True, doc="The template to pick."),)

        async def _execute(
            self, page, step: StepConfig,
            resolver, context: ExecutionContext, behaviour=None,
        ) -> StepResult:
            template_id = step.extra.get("template_id")
            if not template_id:
                return StepResult(
                    step=step, status="failed",
                    error="pathly_wizard_select_template: missing required extra field 'template_id'",
                )
            try:
                from poms.pathly.pages.wizard_page import WizardPage

                driver = self._driver(page)
                wizard = self._build_pom(
                    WizardPage, driver, "electron://pathly-wizard",
                    page=page, resolver=resolver, behaviour=behaviour,
                )
                if not await wizard.select_template(template_id):
                    return StepResult(
                        step=step, status="failed",
                        error="pathly_wizard_select_template: the element did not resolve on the "
                              "attached page — wrong screen, or the "
                              "data-testid is missing from Pathly Studio",
                    )
                return StepResult(step=step, status="passed")
            except Exception as e:
                logger.error("pathly_wizard_select_template failed: %s", e)
                return StepResult(step=step, status="failed", error=str(e))

    class PathlyWizardSetNameAction(GlueAction):
        """Type the flow name in the wizard."""

        action_name = "pathly_wizard_set_name"
        params = (
            Param("name", "text", required=True, aliases=("flow_name",), doc="The flow's name."),
        )

        async def _execute(
            self, page, step: StepConfig,
            resolver, context: ExecutionContext, behaviour=None,
        ) -> StepResult:
            name = step.extra.get("name") or step.extra.get("flow_name")
            if not name:
                return StepResult(
                    step=step, status="failed",
                    error="pathly_wizard_set_name: missing required field 'name' in extra",
                )
            try:
                from poms.pathly.pages.wizard_page import WizardPage

                driver = self._driver(page)
                wizard = self._build_pom(
                    WizardPage, driver, "electron://pathly-wizard",
                    page=page, resolver=resolver, behaviour=behaviour,
                )
                if not await wizard.set_name(name):
                    return StepResult(
                        step=step, status="failed",
                        error="pathly_wizard_set_name: the element did not resolve on the "
                              "attached page — wrong screen, or the "
                              "data-testid is missing from Pathly Studio",
                    )
                return StepResult(step=step, status="passed")
            except Exception as e:
                logger.error("pathly_wizard_set_name failed: %s", e)
                return StepResult(step=step, status="failed", error=str(e))

    class PathlyWizardNextAction(GlueAction):
        """Advance the wizard one step."""

        action_name = "pathly_wizard_next"
        params = ()

        async def _execute(
            self, page, step: StepConfig,
            resolver, context: ExecutionContext, behaviour=None,
        ) -> StepResult:
            try:
                from poms.pathly.pages.wizard_page import WizardPage

                driver = self._driver(page)
                wizard = self._build_pom(
                    WizardPage, driver, "electron://pathly-wizard",
                    page=page, resolver=resolver, behaviour=behaviour,
                )
                if not await wizard.click_next():
                    return StepResult(
                        step=step, status="failed",
                        error="pathly_wizard_next: the element did not resolve on the "
                              "attached page — wrong screen, or the "
                              "data-testid is missing from Pathly Studio",
                    )
                return StepResult(step=step, status="passed")
            except Exception as e:
                logger.error("pathly_wizard_next failed: %s", e)
                return StepResult(step=step, status="failed", error=str(e))

    class PathlyWizardSaveAction(GlueAction):
        """Save the flow the wizard has built."""

        action_name = "pathly_wizard_save"
        params = ()

        async def _execute(
            self, page, step: StepConfig,
            resolver, context: ExecutionContext, behaviour=None,
        ) -> StepResult:
            try:
                from poms.pathly.pages.wizard_page import WizardPage

                driver = self._driver(page)
                wizard = self._build_pom(
                    WizardPage, driver, "electron://pathly-wizard",
                    page=page, resolver=resolver, behaviour=behaviour,
                )
                if not await wizard.click_save():
                    return StepResult(
                        step=step, status="failed",
                        error="pathly_wizard_save: the element did not resolve on the "
                              "attached page — wrong screen, or the "
                              "data-testid is missing from Pathly Studio",
                    )
                return StepResult(step=step, status="passed")
            except Exception as e:
                logger.error("pathly_wizard_save failed: %s", e)
                return StepResult(step=step, status="failed", error=str(e))

    @classmethod
    def register(cls, registry) -> None:
        cls.register_actions(
            registry,
            cls.PathlyOpenWizardAction(),
            cls.PathlyWizardSelectTemplateAction(),
            cls.PathlyWizardSetNameAction(),
            cls.PathlyWizardNextAction(),
            cls.PathlyWizardSaveAction(),
        )
