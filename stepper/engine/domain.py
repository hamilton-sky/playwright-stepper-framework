"""
engine/domain.py — what a domain is, and the registry of them.

A domain is a kind of session a run acts on: a browser, a SQLite connection,
an HTTP API, the user's Mac. The engine owns the contract; each domain's own
package registers itself with ``register_domain``. The web domain is
registered by ``stepper/domains/web/session.py``, alongside its session adapter.

This module used to be the top half of ``bootstrap/session.py``, which meant
every non-browser domain imported its contract from the module that launches
browsers. That module (now ``domains/web/session.py``) still re-exports every name here.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Callable

from stepper.engine.runner.hooks import StepHook
from stepper.engine.runner.when_eval import ConditionRegistry, core_conditions

logger = logging.getLogger(__name__)

__all__ = [
    "Domain", "DomainNotReadyError", "register_domain", "get_domain",
    "domain_names", "no_hooks", "no_shared", "no_preflight",
]


# ── Domains with nothing to open ──────────────────────────────────────────────

def no_hooks(screenshots_dir=None, **_options) -> list[StepHook]:
    """For a domain with nothing to do around a step."""
    return []


@asynccontextmanager
async def no_shared(cfg=None, settings=None):
    """For a domain with nothing to share between runs."""
    yield None


def no_preflight(cfg=None, settings=None) -> list[str]:
    """
    For a domain that needs nothing beyond being registered.

    The noop domain is the honest case: NullSession opens a bare object, so
    there is no credential, binary or endpoint that could be absent.
    """
    return []


# ── The registry ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Domain:
    """
    What the composition root needs from a domain to build one run.

    session    : (cfg, settings, test_reporter, *, shared) -> SessionAdapter
    hooks      : (screenshots_dir, **options) -> list[StepHook]; options are
                 run settings such as screenshots="every"|"failures" — a
                 domain ignores the ones it has no use for
    shared     : (cfg, settings) -> async context manager yielding a handle
    conditions : () -> ConditionRegistry, this domain's `when` vocabulary
    preflight  : (cfg, settings) -> list[str], what is missing; [] means ready
    """

    name: str
    session: Callable[..., Any]
    hooks: Callable[..., list] = field(default=no_hooks)
    shared: Callable[..., Any] = field(default=no_shared)
    conditions: Callable[[], ConditionRegistry] = field(default=core_conditions)
    preflight: Callable[..., list] = field(default=no_preflight)


class DomainNotReadyError(RuntimeError):
    """
    A domain this run needs reported something missing from the environment.

    Raised at plan time, before a session opens, with every reason from every
    unready domain — the same all-errors-at-once principle PlanValidator uses.
    `missing` maps domain name to its reasons, for a caller that wants to
    render them rather than print the message.
    """

    def __init__(self, message: str, missing: dict[str, list[str]]):
        super().__init__(message)
        self.missing = missing


_DOMAINS: dict[str, Domain] = {}


def register_domain(domain: Domain) -> Domain:
    """
    Add a domain. Re-registering the same name replaces it, which is what a
    test that swaps in a fake domain wants; registering a *different* domain
    under a name already taken is how two domains silently shadow each other,
    so it is not allowed.
    """
    existing = _DOMAINS.get(domain.name)
    if existing is not None and existing != domain:
        raise ValueError(
            f"Domain '{domain.name}' is already registered to "
            f"{existing.session!r}. Pick another name, or pass the same Domain."
        )
    _DOMAINS[domain.name] = domain
    logger.debug(f"Registered domain: {domain.name}")
    return domain


def get_domain(name: str) -> Domain:
    domain = _DOMAINS.get(name)
    if domain is None:
        raise ValueError(
            f"Unknown domain: '{name}'. Registered: {sorted(_DOMAINS)}"
        )
    return domain


def domain_names() -> list[str]:
    return sorted(_DOMAINS)
