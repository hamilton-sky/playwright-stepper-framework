from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from stepper.domains.web.conditions import web_conditions
from stepper.engine.actions.flow import ParallelAction
from stepper.engine.interfaces import ExecutionContext, StepConfig, StepResult
from stepper.engine.session import SessionSet


@pytest.mark.parametrize("mode", ["tabs", "isolated_browser"])
async def test_parallel_guards_use_child_page_and_borrow_other_sessions(mode):
    tab = SimpleNamespace(url="about:blank", close=AsyncMock())
    run_page = SimpleNamespace(
        url="https://example.test/parent",
        context=SimpleNamespace(new_page=AsyncMock(return_value=tab)),
    )
    handle = object()
    launcher = SimpleNamespace(
        create_page=AsyncMock(return_value=(handle, tab)),
        release=AsyncMock(),
    )
    custom_session = object()
    adapter = SimpleNamespace(open=AsyncMock(return_value=custom_session), close=AsyncMock())
    sessions = SessionSet({"test_domain": adapter})
    sessions.adopt("web", SimpleNamespace(close=AsyncMock()), run_page)
    predicate = AsyncMock(return_value=True)
    conditions = web_conditions().register("custom_ready", predicate, "test_domain")
    child = {"action": "reader", "when": {"all": [
        {"url_contains": "about:blank"}, {"custom_ready": ["opaque", False]},
    ]}}
    reader = SimpleNamespace(domain="web", read_only=True, execute=AsyncMock())
    reader.execute.side_effect = lambda page, step, *_: StepResult(step=step, status="passed")
    parallel = ParallelAction(Mock(create=Mock(return_value=reader)), launcher, conditions)
    parallel.set_sessions(sessions)
    step = StepConfig(action="parallel", extra={"mode": mode, "steps": [child]})
    context = ExecutionContext()

    result = await parallel.execute(run_page, step, None, context)

    assert result.status == "passed"
    predicate.assert_awaited_once_with(custom_session, ["opaque", False], context)
    reader.execute.assert_awaited_once()
    assert reader.execute.await_args.args[0] is tab
    assert await sessions.get("web") is run_page
    adapter.close.assert_not_awaited()
    if mode == "tabs":
        tab.close.assert_awaited_once()
    else:
        launcher.release.assert_awaited_once_with(handle)
