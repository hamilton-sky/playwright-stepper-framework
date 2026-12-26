"""The Compare page and its one-file copy: two saved runs, with the pictures side by side."""
import json
import re
import secrets
import struct

import pytest

from starlette.testclient import TestClient

import stepper.bootstrap.project as project
from stepper.ui.app import create_app

PORT = 8765
BEFORE, AFTER = "2026-12-26_10-00-00_shop_001", "2026-12-26_11-00-00_shop_001"
QUERY = f"?before={BEFORE}&after={AFTER}"


def _png(width=1000, height=500, tail=b""):
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", width, height) + tail


def _v(text="Total", y=100, **more):
    return {"rule": "clipped-text", "selector": f"p.{text.lower()}", "text": text, "detail": f"{text} is cut off",
            "rect": {"x": 100, "y": y, "width": 200, "height": 50}, **more}


def _run(home, run_id, pages, *, viewport="1000x500", size_run=None):
    """`pages`: {name: (violations, picture bytes or None)}"""
    run = home / "reports" / run_id
    (run / "screenshots").mkdir(parents=True)
    steps = []
    for name, (violations, picture) in pages.items():
        steps.append({"action": "navigate", "description": name, "status": "passed"})
        shot = f"step_{len(steps) + 1:02d}_assert_layout.png"
        if picture:
            (run / "screenshots" / shot).write_bytes(picture)
        steps.append({"action": "assert_layout", "description": name, "error": "x" if violations else "",
                      "status": "failed" if violations else "passed", "screenshots": [shot] if picture else [],
                      "output": {"violations": violations, "rules": ["clipped-text"]}})
    _write(run, steps, viewport, size_run)


def _write(run, steps, viewport="1000x500", size_run=None):
    steps = [{"num": i, **s} for i, s in enumerate(steps, 1)]
    (run / "results.json").write_text(json.dumps({"steps": steps}))
    (run / "flow.json").write_text(json.dumps({"name": "shop", "steps": [
        {"action": s["action"], "description": s["description"]} for s in steps]}))
    (run / "metadata.json").write_text(json.dumps({
        "run_options": {"viewport": viewport}, **({"size_run": size_run} if size_run else {})}))
    (run / "summary.json").write_text(json.dumps({
        "suite": "shop", "started_at": "2026-12-26T10:00:00", "total_steps": len(steps),
        "failed": sum(s["status"] == "failed" for s in steps)}))


@pytest.fixture
def home(tmp_path, monkeypatch):
    folder = (tmp_path / "proj").resolve()
    project.init_project(folder)
    monkeypatch.setenv("STEPPER_HOME", str(folder))
    return folder


@pytest.fixture
def client(home):
    secret = secrets.token_urlsafe(32)
    c = TestClient(create_app(port=PORT, token=secret), base_url=f"http://127.0.0.1:{PORT}")
    c.cookies.set("stepper_ui", secret)
    return c


@pytest.fixture
def two_runs(home):
    same = _png(tail=b"same")
    _run(home, BEFORE, {"cart": ([_v("Tax")], _png(tail=b"old")), "help": ([], same), "terms": ([], _png(tail=b"1"))})
    _run(home, AFTER, {"cart": ([_v("Pay")], _png(tail=b"new")), "help": ([], same), "terms": ([], _png(tail=b"2"))})


def test_the_page_shows_problems_and_both_pictures(client, two_runs):
    page = client.get("/compare" + QUERY)
    assert page.status_code == 200
    assert "1 new problem." in page.text and "Pay is cut off" in page.text and "Tax is cut off" in page.text
    for run in (BEFORE, AFTER):
        address = f"/runs/{run}/screenshots/step_02_assert_layout.png"
        assert f'src="{address}"' in page.text and client.get(address).status_code == 200


def test_only_changed_screens_have_pictures(client, two_runs):
    text = client.get("/compare" + QUERY).text
    assert "step_04_assert_layout.png" not in text                  # help: same picture, no problems
    assert re.search(r"Nothing changed</h2><p>help<", text)
    assert "step_06_assert_layout.png" in text                      # terms: only the picture differs
    assert "The picture changed, and the checks found nothing new or fixed" in text


def test_a_new_problem_is_boxed_where_it_is(client, two_runs):
    text = client.get("/compare" + QUERY).text
    assert 'cmp-mark--new" title="clipped-text: Pay is cut off" style="left:10.0%;top:20.0%;width:20.0%;height:10.0%"' in text
    assert 'cmp-mark--fixed" title="clipped-text: Tax is cut off"' in text


def test_a_problem_below_the_picture_is_said_not_hidden(client, home):
    _run(home, BEFORE, {"cart": ([], _png())})
    _run(home, AFTER, {"cart": ([_v(y=900)], _png())})
    text = client.get("/compare" + QUERY).text
    assert "1 of these is outside the picture" in text and "cmp-mark--new" not in text


def test_a_whole_page_picture_the_flow_took_wins(client, home):
    for run_id, found in ((BEFORE, []), (AFTER, [_v(y=900)])):
        _run(home, run_id, {})
        run = home / "reports" / run_id
        for name, height in (("auto.png", 500), ("whole.png", 2000)):
            (run / "screenshots" / name).write_bytes(_png(height=height))
        _write(run, [{"action": "assert_layout", "description": "cart", "screenshots": ["auto.png"],
                      "status": "failed" if found else "passed", "output": {"violations": found}},
                     {"action": "web_screenshot", "description": "cart", "status": "passed", "screenshots": ["whole.png"]}])
    text = client.get("/compare" + QUERY).text
    assert "whole.png" in text and "auto.png" not in text and "top:45.0%" in text


def test_the_saved_file_needs_no_server(client, two_runs):
    got = client.get("/compare/file" + QUERY)
    assert got.status_code == 200 and 'attachment; filename="compare_shop.html"' in got.headers["content-disposition"]
    assert got.text.count('src="data:image/png;base64,') == 4       # cart and terms, not help
    assert not re.search(r'(?:src|href)="/', got.text) and "Pay is cut off" in got.text
    assert "data-compare" in got.text and "querySelectorAll" in got.text


def test_what_a_run_says_is_escaped(client, home):
    bad = "<script>alert(1)</script>"
    _run(home, BEFORE, {bad: ([], _png())})
    _run(home, AFTER, {bad: ([_v(detail=bad, help_url="javascript:alert(1)")], _png())})
    for address in ("/compare", "/compare/file"):
        text = client.get(address + QUERY).text
        assert bad not in text and "javascript:alert" not in text


def test_a_run_without_pictures_still_shows_its_problems(client, home):
    _run(home, BEFORE, {"cart": ([], None)})
    _run(home, AFTER, {"cart": ([_v()], None)})
    text = client.get("/compare" + QUERY).text
    assert "Total is cut off" in text and "This run kept no picture here" in text


def test_what_was_not_compared_is_on_the_page(client, home):
    _run(home, BEFORE, {"cart": ([], _png())})
    _run(home, AFTER, {"cart": ([], _png()), "pay": ([], _png())})
    text = client.get("/compare" + QUERY).text
    assert "Nothing new, but not everything was compared" in text and "the check is not in this run" in text


def test_runs_with_no_size_in_common_still_answer(client, home):
    _run(home, BEFORE, {"cart": ([], _png())}, viewport="390x844")
    _run(home, AFTER, {"cart": ([], _png())})
    page = client.get("/compare" + QUERY)
    assert page.status_code == 200 and "there is no after run at this size" in page.text


@pytest.mark.parametrize("query", [f"?before={BEFORE}&after=nope", "?before=../../etc&after=x",
                                   f"?before={BEFORE}&after={BEFORE}"])
def test_wrong_runs_get_a_reason(client, two_runs, query):
    page = client.get("/compare" + query)
    assert page.status_code == 400 and "These runs cannot be compared" in page.text
    assert client.get("/compare/file" + query).status_code == 400
    assert client.get("/compare/file").status_code == 400


def test_choosing_lists_the_flows_runs_and_sizes_once(client, home):
    for second, size in enumerate(("phone", "desktop")):
        _run(home, f"2026-12-26_12-00-0{second}_shop_001", {"cart": ([], None)}, viewport=size,
             size_run={"group": "g", "size": size, "row": 1})
    _run(home, BEFORE, {"cart": ([], None)})
    _run(home, "2026-12-26_09-00-00_other_001", {"cart": ([], None)})
    text = client.get(f"/compare?after={BEFORE}").text
    assert text.count("&middot; 2 sizes") == 2                      # once in each list
    assert "other_001" not in text and f'value="{BEFORE}" selected' in text
    assert "&middot; other" in client.get("/compare").text


def test_choosing_says_the_size_and_does_not_hide_a_failed_one(client, home):
    _run(home, BEFORE, {"cart": ([], None)}, viewport="390x844@mobile")
    _run(home, AFTER, {"cart": ([], None)}, viewport="")
    for second, (size, found) in enumerate((("phone", [_v()]), ("desktop", []))):
        _run(home, f"2026-12-26_12-00-0{second}_shop_001", {"cart": (found, None)}, viewport=size,
             size_run={"group": "g", "size": size, "row": 1})
    text = client.get("/compare").text
    assert "&middot; Phone 390×844<" in text and "&middot; Desktop 1280×800<" in text
    assert "Failed &middot; 2 sizes" in text


def test_reports_and_a_run_link_to_it(client, two_runs):
    assert 'href="/compare"' in client.get("/reports").text
    assert f'href="/compare?after={AFTER}"' in client.get(f"/runs/{AFTER}").text


def test_no_runs_yet(client):
    page = client.get("/compare")
    assert page.status_code == 200 and "No runs to compare" in page.text
