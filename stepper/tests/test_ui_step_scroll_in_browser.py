"""
Clicking a step brings its JSON into view, in a real chromium.

Not in the unit suite (it needs a browser): run it with
    pytest stepper/tests/test_ui_step_scroll_in_browser.py
BROWSER_EXECUTABLE_PATH points at a chromium Playwright did not download itself.
"""
from __future__ import annotations

import json
import os
import secrets

import pytest
import pytest_asyncio
from starlette.testclient import TestClient

import stepper.bootstrap.project as project
from stepper.ui.app import create_app

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
RUN_ID = "2026-12-15_10-00-00_long_flow_001"
STEPS = 12
FLOW = {"name": "Long flow", "steps": [
    {"action": "noop_set", "description": f"store value {n}", "extra": {"key": f"k{n}", "value": [n, n, n, n]}}
    for n in range(1, STEPS + 1)]}

# Where step n's first line is: inside the code panel's own view, and inside the window.
IN_VIEW = """n => {
  const pre = document.querySelector('[data-codeview] .code').getBoundingClientRect();
  const row = document.getElementById('flow-step-' + n).getBoundingClientRect();
  return { panel: row.top >= pre.top - 1 && row.bottom <= pre.bottom + 1,
           page: row.top >= 0 && row.bottom <= innerHeight, fromTop: row.top - pre.top };
}"""


@pytest.fixture
def client(tmp_path, monkeypatch):
    folder = (tmp_path / "proj").resolve()
    project.init_project(folder)
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    flows = folder / "domains" / "noop" / "workflows"
    flows.mkdir(parents=True, exist_ok=True)
    (flows / "long_flow.json").write_text(json.dumps(FLOW))
    run = folder / "reports" / RUN_ID
    (run / "screenshots").mkdir(parents=True)
    (run / "logs").mkdir()
    (run / "flow.json").write_text(json.dumps(FLOW))
    (run / "results.json").write_text(json.dumps({"test_id": RUN_ID, "steps": [
        {"num": n, "action": "noop_set", "description": f"store value {n}", "status": "passed",
         "duration_ms": 1, "screenshots": [], "error": ""} for n in range(1, STEPS + 1)]}))
    (run / "summary.json").write_text(json.dumps({
        "suite": "long_flow", "started_at": "2026-12-15T10:00:00", "total_steps": STEPS,
        "passed": STEPS, "failed": 0, "skipped": 0, "total_duration_ms": STEPS}))
    token = secrets.token_urlsafe(32)
    c = TestClient(create_app(port=PORT, token=token), base_url=ORIGIN)
    c.cookies.set("stepper_ui", token)
    return c


@pytest_asyncio.fixture
async def open_page(client):
    """Open a UI page at a window size; the app answers in-process, no server."""
    from playwright.async_api import async_playwright

    async def serve(route):
        r = client.get(route.request.url.removeprefix(ORIGIN).split("#")[0])
        await route.fulfill(status=r.status_code, headers=dict(r.headers), body=r.content)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=os.environ.get("BROWSER_EXECUTABLE_PATH") or None)

        async def _open(path, width=1440, height=900):
            page = await browser.new_page(viewport={"width": width, "height": height},
                                          reduced_motion="reduce")
            await page.route("**/*", serve)
            await page.goto(ORIGIN + path)
            return page

        yield _open
        await browser.close()


async def _assert_in_view(page, n):
    at = await page.evaluate(IN_VIEW, n)
    assert at["panel"] and at["page"], f"step {n} is out of view: {at}"
    return at


@pytest.mark.parametrize("size", [(1440, 900), (390, 844)], ids=["desktop", "phone"])
async def test_every_step_click_shows_that_step(open_page, size):
    page = await open_page("/flows/long_flow", *size)
    # Down, up, and the same step twice: the result never depends on where the panel was.
    for n in [*range(1, STEPS + 1), 6, 3, 3]:
        await page.click(f'[data-outline="{n}"]')
        await _assert_in_view(page, n)
    at = await _assert_in_view(page, 3)
    assert at["fromTop"] < 60, "a step with room below it sits at the top of the panel"


async def test_a_step_click_works_after_the_steps_were_folded(open_page):
    page = await open_page("/flows/long_flow")
    await page.click("[data-fold-steps]")
    await page.click('[data-outline="5"]')
    await _assert_in_view(page, 5)


async def test_a_link_to_a_step_opens_on_it(open_page):
    page = await open_page("/flows/long_flow#flow-step-7")
    await _assert_in_view(page, 7)


async def test_show_in_flow_on_a_run_shows_that_step(open_page):
    page = await open_page(f"/runs/{RUN_ID}")
    for n in (4, 9, 2):
        await page.click("#tab-steps")
        await page.click(f'.step-row[data-step="{n}"] .step-toggle')
        await page.click(f'[data-goto-flow="{n}"]')
        await _assert_in_view(page, n)
