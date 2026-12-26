"""
A web session that fails while starting leaves nothing running.

WebSession.open() starts Playwright, a browser, a context and a page, one after
the other. When a later one failed, nobody closed the earlier ones: open() had
not returned, so the run did not know there was anything to close.

Stand-ins only — no browser and no network.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from stepper.bootstrap.pipeline import build_pipeline
from stepper.domains.web.anti_detection import AntiDetection
from stepper.domains.web.session import WebSession
from stepper.engine.session import SessionSet

STAGES = ("launch", "context", "page", "patches")


@pytest.fixture
def stack(monkeypatch):
    """Playwright, browser, context and page doubles, wired the way open() finds them."""
    page = MagicMock()
    context = MagicMock(new_page=AsyncMock(return_value=page), close=AsyncMock())
    browser = MagicMock(new_context=AsyncMock(return_value=context), close=AsyncMock())
    pw = MagicMock(stop=AsyncMock())
    launch = AsyncMock(return_value=browser)
    patches = AsyncMock()

    starter = MagicMock(start=AsyncMock(return_value=pw))
    monkeypatch.setattr(AntiDetection, "get_playwright",
                        staticmethod(lambda: MagicMock(return_value=starter)))
    monkeypatch.setattr(AntiDetection, "apply_page_patches", patches)
    monkeypatch.setattr("stepper.domains.web.launch.launch_browser", launch)
    monkeypatch.delenv("STEPPER_VIEWPORT", raising=False)
    return SimpleNamespace(pw=pw, browser=browser, context=context, page=page, stages={
        "launch": launch, "context": browser.new_context,
        "page": context.new_page, "patches": patches})


def _session(shared=None) -> WebSession:
    cfg = SimpleNamespace(headless=True, record_video=False, slow_mo_ms=None)
    settings = SimpleNamespace(browser="chromium", slow_mo=0, storage_state_path=None)
    return WebSession(cfg, settings, shared=shared)


@pytest.mark.parametrize("stage", STAGES)
async def test_a_failure_at_any_stage_closes_what_was_started(stack, stage):
    stack.stages[stage].side_effect = RuntimeError(f"{stage} failed")
    sessions = SessionSet({"web": _session()}, primary="web")

    with pytest.raises(RuntimeError, match=f"{stage} failed"):
        await sessions.get("web")

    started = STAGES.index(stage)
    assert stack.context.close.await_count == (started >= STAGES.index("page"))
    assert stack.browser.close.await_count == (started >= STAGES.index("context"))
    assert stack.pw.stop.await_count == 1


async def test_a_shared_browser_stays_open_when_the_page_fails(stack):
    stack.stages["page"].side_effect = RuntimeError("page failed")
    sessions = SessionSet({"web": _session(shared=stack.browser)}, primary="web")

    with pytest.raises(RuntimeError, match="page failed"):
        await sessions.get("web")

    stack.context.close.assert_awaited_once()
    stack.browser.close.assert_not_awaited()
    stack.pw.stop.assert_not_awaited()


async def test_a_single_session_handed_to_build_pipeline_is_closed_too(stack):
    """This path opened the session itself, outside the set that would close it."""
    stack.stages["context"].side_effect = RuntimeError("context failed")
    prepared = SimpleNamespace(cfg=SimpleNamespace(domain="web"),
                               settings=SimpleNamespace(), test_reporter=None)

    with pytest.raises(RuntimeError, match="context failed"):
        await build_pipeline(prepared, _session())

    stack.browser.close.assert_awaited_once()
    stack.pw.stop.assert_awaited_once()


async def test_closing_twice_closes_everything_once(stack):
    session = _session()
    await session.open()

    await session.close()
    await session.close()

    for closed in (stack.context.close, stack.browser.close, stack.pw.stop):
        closed.assert_awaited_once()


async def test_closing_again_after_a_failed_close_repeats_nothing(stack):
    stack.context.close.side_effect = RuntimeError("context gone")
    session = _session()
    await session.open()

    with pytest.raises(RuntimeError, match="context gone"):
        await session.close()
    await session.close()

    for closed in (stack.context.close, stack.browser.close, stack.pw.stop):
        closed.assert_awaited_once()


async def test_a_session_can_open_again_after_a_failed_start(stack):
    stack.stages["context"].side_effect = [RuntimeError("context failed"), stack.context]
    sessions = SessionSet({"web": _session()}, primary="web")
    with pytest.raises(RuntimeError, match="context failed"):
        await sessions.get("web")

    assert await sessions.get("web") is stack.page
    await sessions.close_all()

    assert stack.browser.close.await_count == stack.pw.stop.await_count == 2
