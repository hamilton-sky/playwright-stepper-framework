"""The run page's "Search and AI readiness" section."""
import json
import secrets

import pytest

from starlette.testclient import TestClient

import stepper.bootstrap.project as project
from stepper.ui.app import create_app
from stepper.ui.readiness_view import readiness

RUN = "2026-12-27_10-00-00_shop_001"
URL = "https://shop.example/shoes"


def _entry(rule, detail, **more):
    return {"rule": rule, "selector": "head", "text": "", "detail": detail, "fix": f"Fix {rule}.", **more}


def _step(action="assert_seo", violations=(), advice=(), **more):
    return {"num": 2, "action": action, "description": "the shoes", "status": "failed" if violations else "passed",
            "output": {"url": URL, "violations": list(violations), "advice": list(advice)}, "error": "", **more}


@pytest.fixture
def page(tmp_path, monkeypatch):
    folder = (tmp_path / "proj").resolve()
    project.init_project(folder)
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    secret = secrets.token_urlsafe(32)
    client = TestClient(create_app(port=8765, token=secret), base_url="http://127.0.0.1:8765")
    client.cookies.set("stepper_ui", secret)

    def show(*steps):
        run = folder / "reports" / RUN
        (run / "screenshots").mkdir(parents=True)
        rows = [{**s, "num": i} for i, s in enumerate(steps, 1)]
        (run / "results.json").write_text(json.dumps({"steps": rows}))
        (run / "summary.json").write_text(json.dumps({
            "suite": "shop", "started_at": "2026-12-27T10:00:00", "total_steps": len(rows),
            "failed": sum(s["status"] == "failed" for s in rows)}))
        (run / "metadata.json").write_text("{}")
        answer = client.get(f"/runs/{RUN}")
        assert answer.status_code == 200
        text = answer.text
        return text[text.index('id="readiness"'):text.index("whether an AI will quote it")] if 'id="readiness"' in text else ""

    return show


def test_what_fails_and_the_advice_are_shown_apart_with_the_fix(page):
    text = page(_step(violations=[_entry("title", "the page has no title")],
                      advice=[_entry("description", "the page has no description")]))
    fails, advice = text.split("Advice only")
    assert "the page has no title" in fails and "Fix title." in fails and "description" not in fails
    assert "the page has no description" in advice and "Fix description." in advice


def test_both_checks_of_one_page_are_together(page):
    text = page(_step(), _step("assert_ai_ready"))
    assert text.count(URL) == 1 and "Search engines and AI assistants: nothing blocks this page." in text


def test_a_check_with_no_answer_is_never_called_fine(page):
    text = page(_step(status="failed", output=None, error="assert_seo: the server gave no answer\nmore"))
    assert "Not checked: Search engines." in text and "gave no answer" in text and "nothing blocks" not in text


def test_a_run_without_these_checks_looks_as_before(page):
    assert page({"action": "navigate", "description": "open", "status": "passed", "output": None}) == ""


def test_what_a_page_says_is_escaped(page):
    text = page(_step(violations=[_entry("title", "x", text="<img src=x onerror=alert(1)>")]))
    assert "<img" not in text and "&lt;img" in text


def test_a_skipped_step_and_a_damaged_report_do_no_harm():
    assert readiness([_step(status="skipped")]) == []
    assert readiness([_step(output=[1])])[0]["unchecked"]
    assert readiness([_step(output={"violations": ["x"], "advice": 3})])[0]["problems"] == []
