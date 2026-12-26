"""
domains/web/session.py — the web domain: its session adapters and registration.

Importing this module registers the "web" domain. The domain contract itself
(Domain, register_domain, get_domain, no_hooks, …) lives in
``stepper/engine/domain.py`` and is re-exported here, because this module was
``bootstrap/session.py`` and every domain used to import the contract from it.

Until now main.run() opened the browser itself: start Playwright, launch a
browser, build a context, build a page — all before a StepRunner existed to use
it. That is leak L4 in docs/universal-runner-plan.md, and it is why the only
shipped entry point could not run a workflow that has no browser in it.

The composition root now asks a *domain* for those things instead. A domain is
a few factories:

    session    what the run acts on, opened and closed per run
    hooks      what runs around every step (engine/runner/hooks.py)
    shared     a resource several runs in one invocation may share
    preflight  what is missing here, checked before anything opens (M5)

Only the web domain is registered here. The noop domain registers itself the
same way, and a real second domain — AWS, HTTP, a database — would too.

    register_domain(Domain(
        name="aws",
        session=AwsSession,
        hooks=no_hooks,
        shared=no_shared,
    ))

`shared` exists for one real case: `run_data_rows` runs the same workflow once
per data row and reuses a single browser across all of them. That is an
optimisation the web domain offers, not a property of the session contract, so
it lives behind a domain factory rather than in the runner or in main.py. A
domain with nothing to share uses `no_shared`, which yields None.
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from stepper.domains.web.hooks import default_web_hooks
from stepper.domains.web.viewport import (VIEWPORT_VAR, default_viewport,
                                          viewport_from_env)
from stepper.engine.runner.when_eval import ConditionRegistry

# The domain contract lives in the engine; re-exported here, where every
# domain used to import it from.
from stepper.engine.domain import (  # noqa: F401
    _DOMAINS, Domain, DomainNotReadyError, domain_names, get_domain,
    no_hooks, no_preflight, no_shared, register_domain,
)

logger = logging.getLogger(__name__)


# ── The browser's session adapter ─────────────────────────────────────────────

class WebSession:
    """
    SessionAdapter for the browser domain — see engine/session.py.

    open() returns a Playwright Page, which is what every web action and every
    POM already expects as its first argument, so nothing downstream changes.

    Owns the whole stack — Playwright, browser, context, page — unless it is
    handed a browser through `shared`, in which case it owns only the context
    and the page and leaves the browser to whoever opened it.
    """

    domain = "web"

    def __init__(self, cfg, settings, test_reporter=None, *, shared=None):
        self._cfg           = cfg
        self._settings      = settings
        self._test_reporter = test_reporter
        self._browser       = shared
        self._owns_browser  = shared is None
        self._pw            = None
        self._closed        = False
        self.context        = None
        self.page           = None

    async def open(self):
        """Start what is not already running and hand back a live page."""
        from stepper.domains.web.anti_detection import AntiDetection
        from stepper.domains.web.launch import launch_browser

        # A session may open again after a failed start: hold nothing of the last try.
        self._closed = False
        self.context = self.page = None
        if self._owns_browser:
            self._pw = self._browser = None
            async_playwright = AntiDetection.get_playwright()
            self._pw = await async_playwright().start()
            self._browser = await launch_browser(
                self._pw, self._settings.browser,
                self._cfg.headless, _slow_mo(self._cfg, self._settings),
            )

        # STEPPER_VIEWPORT=390x844[@mobile] (or `run --viewport`), else 1280x800.
        # A malformed value was already refused by preflight; a caller that
        # skipped it gets the ValueError here rather than a default window.
        viewport = viewport_from_env() or default_viewport()
        context_kwargs: dict = viewport.context_kwargs()
        context_kwargs.update(AntiDetection.context_kwargs())

        storage = self._settings.storage_state_path
        if storage and Path(str(storage)).exists():
            context_kwargs["storage_state"] = str(storage)
            logger.info(f"Loaded session from {storage}")

        reporter = self._test_reporter
        if self._cfg.record_video and reporter and reporter.manager.current_test_dir:
            videos_dir = reporter.manager.current_test_dir / "videos"
            videos_dir.mkdir(parents=True, exist_ok=True)
            context_kwargs["record_video_dir"]  = str(videos_dir)
            context_kwargs["record_video_size"] = viewport.as_size()
            logger.info(f"Recording video → {videos_dir}")

        self.context = await self._browser.new_context(**context_kwargs)
        self.page    = await self.context.new_page()
        await AntiDetection.apply_page_patches(self.page)
        return self.page

    async def close(self) -> None:
        """
        Close what this session opened, in the order run() used to close it.

        Nested finallys rather than a try/except each: every stage still runs
        when an earlier one fails — closing the context is what flushes a
        recorded video, and a browser left running outlives the process — but
        the first failure still propagates, as it did before.

        Also called when open() failed part-way, so any stage may be missing.
        A second close() does nothing.
        """
        if self._closed:
            return
        self._closed = True
        try:
            if self.context is not None:
                await self.context.close()
        finally:
            try:
                if self._owns_browser and self._browser is not None:
                    await self._browser.close()
            finally:
                if self._owns_browser and self._pw is not None:
                    await self._pw.stop()


# ── Attaching to Electron instead of launching a browser ─────────────────────

def electron_cdp_port() -> int | None:
    """
    The CDP port to attach to, or None when this run should launch a browser.

    One environment variable rather than a field on every site's Settings:
    `Settings` is deliberately per-site (see poms/shared/config.py on why), and
    "attach to a desktop app instead of launching chromium" is a property of the
    *invocation*, not of SauceDemo or OpenLibrary. It reads the same way as
    BROWSER_EXECUTABLE_PATH, which is the other escape hatch of this shape.

        STEPPER_ELECTRON_CDP_PORT=9222 python stepper/main.py run pathly_smoke
    """
    from stepper.domains.web.launch import ELECTRON_PORT_VAR

    raw = os.environ.get(ELECTRON_PORT_VAR, "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        logger.warning("%s=%r is not a port number — launching a browser instead",
                       ELECTRON_PORT_VAR, raw)
        return None


class ElectronSession:
    """
    SessionAdapter for a *running* Electron app, attached to over CDP.

    Still the **web** domain. Electron renders a DOM, so every web action, every
    POM and the whole resolver cascade apply unchanged — the only thing that
    differs is where the Page comes from. Giving it a domain of its own would
    mean `click` and `fill`, which declare `domain = "web"`, routing to a
    browser this run never wanted.

    The lifecycle is the mirror image of WebSession's, and that is the point of
    keeping it an adapter. WebSession *launched* everything it holds, so it
    closes everything. This one attached to a process someone else started:

        it owns    the Playwright handle and the CDP connection
        it does not own    the app, its context, or any page in it

    So close() disconnects and stops Playwright, and touches nothing else.
    Closing `contexts[0]` here would close the window the person is watching.
    """

    domain = "web"

    def __init__(self, cfg, settings, test_reporter=None, *, shared=None,
                 port: int | None = None):
        self._cfg      = cfg
        self._settings = settings
        self._port     = port if port is not None else electron_cdp_port()
        self._timeout_ms = int(os.environ.get("STEPPER_ELECTRON_TIMEOUT_MS", "30000"))
        self._pw      = None
        self._browser = None
        self.context  = None
        self.page     = None

    async def open(self):
        from stepper.domains.web.launch import connect_electron_cdp

        if os.environ.get(VIEWPORT_VAR, "").strip():
            logger.warning("%s is ignored: an attached Electron window keeps its own size",
                           VIEWPORT_VAR)
        self._pw, self._browser = await connect_electron_cdp(self._port, self._timeout_ms)
        self.context = self._browser.contexts[0]
        # An Electron window is already a page. Opening a new one would put a
        # blank tab in front of the app rather than driving what is on screen.
        self.page = (self.context.pages[0] if self.context.pages
                     else await self.context.new_page())
        return self.page

    async def close(self) -> None:
        """
        Disconnect. Deliberately not symmetric with WebSession.close.

        Nested finallys for the same reason WebSession uses them: the second
        step still runs when the first raises, and the first failure still
        propagates.
        """
        browser, pw = self._browser, self._pw
        self.context = self.page = self._browser = self._pw = None
        try:
            if browser is not None:
                # For a CDP-attached browser this severs the connection; it does
                # not terminate the application we attached to.
                await browser.close()
        finally:
            if pw is not None:
                await pw.stop()


def web_session(cfg, settings, test_reporter=None, *, shared=None):
    """
    The web domain's session: a launched browser, or a running Electron app.

    One factory rather than two domains, for the reason ElectronSession's
    docstring gives. `shared` belongs to the launched-browser path only — there
    is no browser to reuse across runs when each run attaches to the same
    already-running app.
    """
    if electron_cdp_port() is not None:
        return ElectronSession(cfg, settings, test_reporter)
    return WebSession(cfg, settings, test_reporter, shared=shared)


def _slow_mo(cfg, settings) -> int:
    """`run --slow-mo` when given, else the site's own setting."""
    override = getattr(cfg, "slow_mo_ms", None)
    return settings.slow_mo if override is None else int(override)


@asynccontextmanager
async def web_shared_browser(cfg, settings):
    """One Playwright browser for several runs in one invocation."""
    from stepper.domains.web.anti_detection import AntiDetection
    from stepper.domains.web.launch import launch_browser

    async_playwright = AntiDetection.get_playwright()
    async with async_playwright() as pw:
        browser = await launch_browser(pw, settings.browser,
                                       cfg.headless, _slow_mo(cfg, settings))
        try:
            yield browser
        finally:
            await browser.close()


def web_preflight(cfg=None, settings=None) -> list[str]:
    """
    The browser domain's plan-time check: is there a browser to launch?

    Credentials are deliberately not checked here. They belong to a *site* —
    poms/saucedemo/config.py reads SAUCEDEMO_*, poms/openlibrary/config.py
    reads OPENLIBRARY_* — and the web domain spans all three sites. A domain
    asserting facts about one site's environment would put site knowledge in
    the wrong layer.
    """
    from stepper.domains.web.launch import (ELECTRON_PORT_VAR, browser_preflight,
                                         electron_port_open)

    try:
        viewport_from_env()
    except ValueError as exc:
        return [str(exc)]

    port = electron_cdp_port()
    if port is not None:
        if electron_port_open(port):
            return []
        return [f"nothing is listening on CDP port {port} ({ELECTRON_PORT_VAR} is set), "
                f"so there is no Electron app to attach to — start it with "
                f"--remote-debugging-port={port}"]
    return browser_preflight(getattr(settings, "browser", None) or "chromium")


def web_conditions() -> ConditionRegistry:
    """
    The web domain's `when` vocabulary: core plus url_contains and
    element_exists. Imported lazily so describing the domain does not drag the
    browser condition code in with it.
    """
    from stepper.domains.web.conditions import web_conditions as _web
    return _web()


register_domain(Domain(
    name="web",
    session=web_session,
    hooks=default_web_hooks,
    shared=web_shared_browser,
    conditions=web_conditions,
    preflight=web_preflight,
))
