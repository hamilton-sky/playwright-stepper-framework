"""
sites/http/register.py — Registers the http domain and its actions.

A non-browser domain on the pattern of sites/db/: session, preflight and
actions are all declared from this folder, and bootstrap.infra.register_all_sites
finds it by the `sites/*/register.py` glob. No file outside this directory
names the http domain.

The Domain is a module-level constant for the reason sites/db/register.py
gives: register() runs more than once per process, and register_domain refuses
to replace a domain with a *different* object under the same name.
"""

from __future__ import annotations

from stepper.bootstrap.session import Domain, no_hooks, no_shared, register_domain
from stepper.sites.http.session import HttpSession, http_preflight

HTTP_DOMAIN = Domain(
    name="http",
    session=HttpSession,
    hooks=no_hooks,            # nothing to screenshot, nothing to wait for
    shared=no_shared,          # one client per run; no cross-run handle
    preflight=http_preflight,
)


def register(registry, screenshots_dir=None) -> None:
    from stepper.sites.http.pages.http_page import HttpPage

    HttpPage.register(registry)
    register_domain(HTTP_DOMAIN)
