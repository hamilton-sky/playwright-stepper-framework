from __future__ import annotations
import logging
from pathlib import Path

from stepper.bootstrap.discovery import import_register, registered_components

logger = logging.getLogger(__name__)


class SiteRegistrationError(RuntimeError):
    """
    Raised when one or more sites fail to register their actions.

    Carries every failure, not just the first, so one run surfaces all of them —
    same principle as PlanValidator.
    """

    def __init__(self, message: str, failures: dict[str, BaseException]):
        super().__init__(message)
        self.failures = failures


def build_resolver(use_visual_ai: bool):
    from stepper.engine.resolvers.element_resolver import ElementResolver, DefaultResolverFactory
    ai_client = None
    if use_visual_ai:
        import anthropic
        ai_client = anthropic.Anthropic()
    factory = DefaultResolverFactory()
    return ElementResolver(
        strategies=factory.build_cascade(),
        ai_client=ai_client,
        use_visual_ai=use_visual_ai,
    )


# Importing the web domain's session registers the "web" domain, as main.py
# does. The other domains register from their register.py; web has none (its
# actions are the engine's), so without this a catalog or validate_flow built
# outside a run would know no web conditions.
import stepper.domains.web.session  # noqa: E402,F401

# Browser launch, CDP attach and the browser preflight moved to the web
# domain; re-exported here for one release.
from stepper.domains.web.launch import (  # noqa: E402,F401
    ELECTRON_PORT_VAR,
    ElectronConnectError,
    _browsers_root,
    _missing_browser_build,
    browser_preflight,
    connect_electron_cdp,
    electron_port_open,
    launch_browser,
)


def register_all_sites(registry, stepper_root: Path, screenshots_dir=None) -> None:
    """
    Import every site's and domain's ``register.py`` (bootstrap.discovery) and
    let it register its actions.

    A site that fails to import used to be logged as a warning and skipped, which
    turned a typo in one glue file into ``ValueError: Unknown action: 'sd_login'``
    at step 1 — a message that points at the workflow instead of the real cause.
    Failures are now collected and raised together.

    Raises:
        SiteRegistrationError: if any site failed to register.
    """
    failures: dict[str, BaseException] = {}

    for component in registered_components(stepper_root):
        site = component.name
        try:
            mod = import_register(component)
            mod.register(registry, screenshots_dir=screenshots_dir)
        except Exception as exc:
            # Full traceback at ERROR — the summary below only carries the message.
            logger.error("Site '%s' failed to register", site, exc_info=True)
            failures[site] = exc

    if failures:
        detail = "\n".join(
            f"  - {site}: {type(exc).__name__}: {exc}" for site, exc in failures.items()
        )
        raise SiteRegistrationError(
            f"{len(failures)} site(s) failed to register their actions:\n{detail}\n"
            "Their actions are not available, so any workflow using them would fail "
            "with 'Unknown action'. Fix the error above, not the workflow.",
            failures,
        )
