"""
The heal loop's injection path (visual bridge → scroll_to / wait, then re-run)
applies the same success test as the cache and cascade paths.

It used to count any re-run status but "failed" as healed — so a re-run whose
element was still not found ("skipped") was reported healed — and it never
read `heal_assert`, the guard a workflow writes to say what a real heal is.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from stepper.engine.interfaces import ActionFactory, ActionStrategy, StepConfig, StepResult
from stepper.engine.healer.visual_bridge import VisualBridge
from stepper.engine.runner.step_runner import StepRunner


class Scripted(ActionStrategy):
    action_name = "target"
    domain = "web"

    def __init__(self, name, statuses):
        self.action_name = name
        self._statuses = list(statuses)
        self.calls = 0

    async def _execute(self, page, step, resolver, context, behaviour=None):
        self.calls += 1
        status = self._statuses[min(self.calls - 1, len(self._statuses) - 1)]
        return StepResult(step=step, status=status, confidence=0.9,
                          error="" if status == "passed" else "not found")


class Factory(ActionFactory):
    def __init__(self, *actions):
        self._by_name = {a.action_name: a for a in actions}

    def create(self, action_name):
        return self._by_name[action_name]


@pytest.fixture
def hidden(monkeypatch):
    async def _hidden(page, step):
        return "hidden"
    monkeypatch.setattr(VisualBridge, "check", _hidden)


def _runner(*actions, url="https://example.test/start"):
    page = MagicMock()
    page.url = url
    behaviour = MagicMock()
    behaviour.inter_step_delay = AsyncMock(return_value=None)
    healer = MagicMock()
    healer.heal = AsyncMock(return_value=[])      # the cascade finds nothing
    return StepRunner(page=page, action_factory=Factory(*actions), reporter=MagicMock(),
                      resolver=MagicMock(), behaviour=behaviour, healer=healer,
                      max_heal_attempts=1, hooks={})


def _step(**kw):
    return StepConfig(action="target", description="click the thing",
                      element={"css": "#thing"}, **kw)


async def test_a_rerun_that_passes_heals_and_records_the_attempt(hidden):
    runner = _runner(Scripted("target", ["failed", "passed"]), Scripted("scroll_to", ["passed"]))

    results, _ = await runner.run([_step()])

    assert results[0].status == "healed"
    assert results[0].heal_attempts == 1
    assert results[0].confidence == 0.9


async def test_a_rerun_still_not_found_is_not_a_heal(hidden):
    runner = _runner(Scripted("target", ["failed", "skipped"]), Scripted("scroll_to", ["passed"]))

    results, _ = await runner.run([_step()])

    assert results[0].status != "healed"


async def test_heal_assert_is_checked_after_an_injection(hidden):
    runner = _runner(Scripted("target", ["failed", "passed"]), Scripted("scroll_to", ["passed"]),
                     url="https://example.test/start")

    results, _ = await runner.run([_step(heal_assert={"url_contains": "/done"})])

    assert results[0].status == "failed"


async def test_heal_assert_that_holds_lets_the_injection_heal(hidden):
    runner = _runner(Scripted("target", ["failed", "passed"]), Scripted("scroll_to", ["passed"]),
                     url="https://example.test/done")

    results, _ = await runner.run([_step(heal_assert={"url_contains": "/done"})])

    assert results[0].status == "healed"
