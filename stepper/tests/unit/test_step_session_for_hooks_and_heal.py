"""
Hooks, the heal loop and the session save see the step's own session.

Before this, StepRunner handed every hook — and every heal-loop DOM read — the
run's *primary* session. In a workflow whose first step was http or db and
which later used the browser, the web ScreenshotHook and CaptchaHook were
given an HTTP client or a database connection, swallowed the error, and the
screenshots were simply missing. And `run()` builds its pipeline from a
SessionSet, which left `Pipeline.context` None, so a login step made the
session save call `None.storage_state`.
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from stepper.engine.interfaces import ActionFactory, ActionStrategy, StepConfig, StepResult
from stepper.engine.runner.hooks import StepHook
from stepper.engine.runner.step_runner import StepRunner
from stepper.engine.session import SessionSet


class _Action(ActionStrategy):
    action_name = "act"

    def __init__(self, domain):
        self.domain = domain

    async def _execute(self, page, step, resolver, context, behaviour=None):
        return StepResult(step=step, status="passed")


class _Factory(ActionFactory):
    def __init__(self, mapping): self._m = mapping
    def create(self, name): return self._m[name]


class _Spy(StepHook):
    def __init__(self):
        self.before_got, self.after_got = [], []

    async def before(self, session, step, idx):
        self.before_got.append(session)

    async def after(self, session, step, result, idx):
        self.after_got.append(session)


class _Adapter:
    def __init__(self, name): self.domain = name
    async def open(self): return f"{self.domain}-session"
    async def close(self): return None


def _runner(primary, hooks, mapping):
    sessions = SessionSet({n: _Adapter(n) for n in ("web", "http")}, primary=primary)
    return StepRunner(
        sessions=sessions, action_factory=_Factory(mapping),
        reporter=MagicMock(record_step=MagicMock()),
        behaviour=MagicMock(inter_step_delay=AsyncMock(return_value=None)),
        hooks=hooks,
    )


async def test_a_web_hook_gets_the_browser_when_the_run_started_on_http():
    web = _Spy()
    runner = _runner("http", {"web": [web]}, {"h": _Action("http"), "w": _Action("web")})

    await runner.run([StepConfig(action="h", description="an api step"),
                      StepConfig(action="w", description="a web step")])

    assert web.before_got == ["web-session"]
    assert web.after_got == ["web-session"]


async def test_session_for_opens_the_steps_domain_not_the_primary():
    runner = _runner("http", {}, {"w": _Action("web")})
    assert await runner._session_for(StepConfig(action="w", description="x")) == "web-session"


async def test_session_for_falls_back_to_the_primary_for_an_unknown_action():
    runner = _runner("http", {}, {})
    await runner._sessions.get("http")
    assert await runner._session_for(StepConfig(action="nope", description="x")) == "http-session"


def test_the_session_save_reads_the_web_adapters_context_from_a_session_set():
    from stepper.bootstrap.pipeline import _browser_context

    browser_context = object()
    web_adapter = SimpleNamespace(context=browser_context)
    sessions = SessionSet({"web": web_adapter, "http": _Adapter("http")}, primary="http")
    pipeline = SimpleNamespace(context=None, sessions=sessions)

    assert _browser_context(pipeline) is browser_context


def test_a_pipeline_that_already_holds_a_context_keeps_it():
    from stepper.bootstrap.pipeline import _browser_context

    held = object()
    assert _browser_context(SimpleNamespace(context=held, sessions=None)) is held


async def test_a_login_with_no_browser_context_does_not_crash(tmp_path):
    from stepper.bootstrap.pipeline import _save_session_if_logged_in

    registry = MagicMock()
    registry.create.return_value = SimpleNamespace(establishes_session=True)
    settings = SimpleNamespace(storage_state_path=tmp_path / "state.json")
    results = [SimpleNamespace(step=SimpleNamespace(action="ol_ensure_login"))]

    await _save_session_if_logged_in(None, settings, None, results, registry)

    assert not (tmp_path / "state.json").exists()
