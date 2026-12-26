"""
`stepper compare`: what one saved run's page checks found that an earlier run's did not.

The promise it must keep is about silence: whatever could not be compared is
named, so "nothing new" is never said about a page nobody measured.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from stepper import agent_api, cli
from stepper.run_compare import compare_runs, format_comparison

BEFORE, AFTER = "2026-12-26_10-00-00_shop_001", "2026-12-26_11-00-00_shop_001"


def _v(rule="clipped-text", selector="main > p", text="Total", detail="text is cut off", **more):
    return {"rule": rule, "selector": selector, "text": text, "detail": detail, **more}


def _check(*violations, action="assert_layout", page="the cart", **more):
    return {"action": action, "description": page, "status": "failed" if violations else "passed",
            "output": {"violations": list(violations), "rules": ["clipped-text"]},
            "error": "found some" if violations else "", **more}


NAVIGATE = {"action": "navigate", "description": "open the cart", "status": "passed"}


def _run(root: Path, run_id: str, *steps, planned=None, viewport="", size_run=None, unfinished=False):
    run = root / "reports" / run_id
    run.mkdir(parents=True)
    rows = [{"num": i, **s} for i, s in enumerate(steps, 1)]
    planned = planned if planned is not None else [
        {k: s[k] for k in ("action", "description", "extra") if k in s} for s in steps]
    (run / "results.json").write_text(json.dumps({"steps": rows}))
    (run / "flow.json").write_text(json.dumps({"name": "shop", "steps": planned}))
    (run / "metadata.json").write_text(json.dumps({
        "run_options": {"viewport": viewport}, **({"size_run": size_run} if size_run else {})}))
    if not unfinished:
        (run / "summary.json").write_text(json.dumps({
            "total_steps": len(rows), "failed": sum(s["status"] == "failed" for s in rows)}))
    return run_id


def _pair(root, before, after):
    _run(root, BEFORE, NAVIGATE, *before)
    _run(root, AFTER, NAVIGATE, *after)
    return compare_runs(BEFORE, AFTER, stepper_root=root)


def _counts(found):
    return tuple(len(found[k]) for k in ("new", "fixed", "still_there", "not_compared"))


# ── new, fixed, still there ───────────────────────────────────────────────────

def test_old_problems_are_subtracted(tmp_path):
    known, gone, added = _v(text="Total"), _v(text="Tax"), _v(text="Pay", selector="main > b")
    found = _pair(tmp_path, [_check(known, gone)], [_check(known, added)])
    assert found["result"] == "new_problems" and _counts(found) == (1, 1, 1, 0)
    assert (found["new"][0]["text"], found["new"][0]["page"], found["new"][0]["step"]) == ("Pay", "the cart", 2)
    assert found["fixed"][0]["text"] == "Tax"


def test_nothing_new_is_clean_although_old_problems_remain(tmp_path):
    found = _pair(tmp_path, [_check(_v())], [_check(_v())])
    assert found["result"] == "clean" and _counts(found) == (0, 0, 1, 0)


def test_a_moved_element_is_the_same_problem(tmp_path):
    found = _pair(tmp_path,
                  [_check(_v(selector="li:nth-of-type(2) > p", rect={"y": 40}))],
                  [_check(_v(selector="li:nth-of-type(3) > p", rect={"y": 90}, text="TOTAL"))])
    assert _counts(found) == (0, 0, 1, 0)


def test_other_text_in_the_same_element_is_the_same_problem(tmp_path):
    found = _pair(tmp_path, [_check(_v(text="3 items", detail="20px over"))],
                  [_check(_v(text="4 items", detail="25px over"))])
    assert _counts(found) == (0, 0, 1, 0)
    assert found["still_there"][0]["detail_before"] == "20px over"


def test_a_second_copy_of_a_known_problem_is_new(tmp_path):
    found = _pair(tmp_path, [_check(_v(selector="li:nth-of-type(1)"))],
                  [_check(_v(selector="li:nth-of-type(1)"), _v(selector="li:nth-of-type(2)"))])
    assert _counts(found) == (1, 0, 1, 0)


def test_another_rule_on_the_same_element_is_new(tmp_path):
    found = _pair(tmp_path, [_check(_v())], [_check(_v(rule="overlap"))])
    assert _counts(found) == (1, 1, 0, 0)


def test_the_same_problem_in_another_frame_is_new(tmp_path):
    found = _pair(tmp_path, [_check(_v(), action="assert_accessible")],
                  [_check(_v(frame="https://pay.test/"), action="assert_accessible")])
    assert _counts(found) == (1, 1, 0, 0)


def _style(value, count, detail, rule="text_sizes"):
    return {"rule": rule, "value": value, "count": count, "detail": detail,
            "examples": [{"selector": "p.note", "text": "Hi"}]}


def test_a_style_value_used_more_often_is_new(tmp_path):
    found = _pair(tmp_path, [_check(_style(13, 2, "13px text"), action="assert_style")],
                  [_check(_style(13, 5, "13px text"), _style(15, 1, "15px text"), action="assert_style")])
    assert _counts(found) == (2, 0, 1, 0)
    assert {(p["count"], p["selector"]) for p in found["new"]} == {(3, "p.note"), (1, "p.note")}


def test_style_spacing_of_two_kinds_is_two_problems(tmp_path):
    found = _pair(tmp_path,
                  [_check(_style(14, 1, "margin 14px is not", "spacing_step"), action="assert_style")],
                  [_check(_style(14, 1, "gap 14px is not", "spacing_step"), action="assert_style")])
    assert _counts(found) == (1, 1, 0, 0)


def test_a_side_margin_that_changed_is_the_same_problem(tmp_path):
    found = _pair(tmp_path,
                  [_check(_style(4, 1, "text is 4px from the left edge", "min_side_margin"), action="assert_style")],
                  [_check(_style(6, 1, "text is 6px from the left edge", "min_side_margin"), action="assert_style")])
    assert _counts(found) == (0, 0, 1, 0)


# ── never called fine ─────────────────────────────────────────────────────────

def _only_reason(found):
    assert found["result"] == "not_compared" and len(found["not_compared"]) == 1, found
    return found["not_compared"][0]["why"]


def test_a_check_only_one_run_has(tmp_path):
    found = _pair(tmp_path, [_check()], [_check(), _check(_v(), page="the menu")])
    assert "before: the check is not in this run" in _only_reason(found)
    assert found["not_compared"][0]["page"] == "the menu"


def test_a_check_the_run_never_reached(tmp_path):
    steps = [NAVIGATE, _check(_v()), _check(page="the menu")]
    _run(tmp_path, BEFORE, *steps)
    _run(tmp_path, AFTER, *steps[:2], planned=[
        {"action": s["action"], "description": s["description"]} for s in steps])
    assert "after: the after run stopped at step 2" in _only_reason(
        compare_runs(BEFORE, AFTER, stepper_root=tmp_path))


def test_a_check_that_could_not_measure(tmp_path):
    broken = {"action": "assert_layout", "description": "the cart", "status": "failed",
              "error": "assert_layout: the layout probes could not run\nmore", "output": None}
    assert _only_reason(_pair(tmp_path, [_check()], [broken])) \
        == "after: assert_layout: the layout probes could not run"


def test_a_step_that_failed_beside_the_checks(tmp_path):
    click = {"action": "click", "description": "open the menu", "status": "failed", "error": "not found"}
    found = _pair(tmp_path, [{**click, "status": "passed"}, _check()], [click, _check()])
    assert _only_reason(found) == "this step failed in the after run: not found"


def test_an_unfinished_run(tmp_path):
    _run(tmp_path, BEFORE, _check())
    _run(tmp_path, AFTER, _check(), unfinished=True)
    assert "the after run did not finish" in _only_reason(compare_runs(BEFORE, AFTER, stepper_root=tmp_path))


def test_a_check_inside_another_step(tmp_path):
    group = {"action": "parallel", "description": "both", "status": "passed",
             "extra": {"steps": [{"action": "assert_accessible"}]}}
    assert "assert_accessible sits inside another step" in _only_reason(
        _pair(tmp_path, [group, _check()], [group, _check()]))


@pytest.mark.parametrize("change", [
    {"output": {"violations": [], "rules": ["overlap"]}}, {"extra": {"min_target": 40}}])
def test_checks_that_asked_different_questions(tmp_path, change):
    assert "different rules or settings" in _only_reason(
        _pair(tmp_path, [_check()], [{**_check(), **change}]))


def test_a_check_skipped_in_one_run_only(tmp_path):
    skipped = {**_check(), "status": "skipped", "output": None}
    assert _only_reason(_pair(tmp_path, [_check()], [skipped])) == "after: the check was skipped"


def test_a_step_added_to_the_flow_does_not_shift_the_checks(tmp_path):
    extra = {"action": "click", "description": "close the banner", "status": "passed"}
    found = _pair(tmp_path, [_check(_v()), _check(page="the menu")],
                  [extra, _check(_v()), _check(page="the menu")])
    assert found["result"] == "clean" and _counts(found) == (0, 0, 1, 0)


# ── screen sizes ──────────────────────────────────────────────────────────────

SIZES = {"phone": "390x844@mobile", "tablet": "768x1024@mobile", "desktop": "1440x900"}


def _sizes(root, hour, names, *steps, group):
    return [_run(root, f"2026-12-26_{hour}-00-0{i}_shop_001", *steps, viewport=SIZES[n],
                 size_run={"group": group, "size": n, "row": 1}) for i, n in enumerate(names)]


def test_one_id_brings_every_size_of_its_command(tmp_path):
    old = _sizes(tmp_path, "10", SIZES, _check(), group="a")
    now = _sizes(tmp_path, "11", SIZES, _check(_v()), group="b")
    found = compare_runs(old[2], now[0], stepper_root=tmp_path)
    assert [(s["size"], s["before"], s["after"]) for s in found["sizes"]] \
        == [(f"{n} {SIZES[n]}", b, a) for n, b, a in zip(SIZES, old, now)]
    assert [p["size"] for p in found["new"]] == [f"{n} {v}" for n, v in SIZES.items()]


def test_a_size_only_one_side_has(tmp_path):
    old = _sizes(tmp_path, "10", ["phone"], _check(), group="a")
    now = _sizes(tmp_path, "11", ["phone", "desktop"], _check(), group="b")
    found = compare_runs(old[0], now[0], stepper_root=tmp_path)
    assert _only_reason(found) == "there is no before run at this size"
    assert found["not_compared"][0]["size"] == "desktop 1440x900"


def test_runs_from_before_the_mark_are_named_one_by_one(tmp_path):
    ids = [_run(tmp_path, f"2026-12-26_1{h}-00-0{i}_shop_001", _check(), viewport=v)
           for h in (0, 1) for i, v in enumerate(SIZES.values())]
    found = compare_runs(",".join(ids[:3]), ", ".join(reversed(ids[3:])), stepper_root=tmp_path)
    assert found["result"] == "clean" and found["checks_compared"] == 3


# ── wrong input, and the command ──────────────────────────────────────────────

def test_wrong_input_is_an_error(tmp_path):
    _run(tmp_path, BEFORE, _check())
    _run(tmp_path, AFTER, NAVIGATE)
    other = _run(tmp_path, "2026-12-26_12-00-00_other_001", _check())
    twin = _run(tmp_path, "2026-12-26_13-00-00_shop_001", _check())
    plain = _run(tmp_path, "2026-12-26_14-00-00_shop_001", NAVIGATE)

    def error(before, after):
        return compare_runs(before, after, stepper_root=tmp_path)["error"]
    assert "no run" in error(BEFORE, "2026-12-26_19-00-00_shop_001")
    assert "after: run_id must be" in error(BEFORE, "../../etc")
    assert "no run id" in error(" , ", AFTER)
    assert "the same run" in error(BEFORE, BEFORE)
    assert "different flows: other, shop" in error(BEFORE, other)
    assert "both runs at the default size" in error(f"{BEFORE},{twin}", AFTER)
    assert "no page checks" in error(AFTER, plain)


@pytest.mark.parametrize("before, after, code, says", [
    ([_check()], [_check()], 0, "shop: Nothing new"),
    ([_check()], [_check(_v())], 1, "shop: 1 new problem\n"),
    ([_check()], [], 2, "Nothing new, but not everything was compared"),
])
def test_exit_codes(tmp_path, monkeypatch, capsys, before, after, code, says):
    _run(tmp_path, BEFORE, NAVIGATE, *before)
    _run(tmp_path, AFTER, NAVIGATE, *after)
    monkeypatch.setattr(agent_api, "_STEPPER_ROOT", tmp_path)
    args = cli.build_parser().parse_args(["compare", BEFORE, AFTER])
    assert args.func(args, None) == code
    assert says in capsys.readouterr().out
    args = cli.build_parser().parse_args(["compare", BEFORE, "nope"])
    assert args.func(args, None) == 2
    assert "error: after: " in capsys.readouterr().err


def test_the_text_names_the_page_the_size_and_the_reason(tmp_path):
    found = _pair(tmp_path, [_check()], [_check(_v()), _check(page="the menu")])
    text = format_comparison(found)
    assert '[clipped-text] main > p "Total"' in text and "the cart (step 2), the default size" in text
    assert "the default size, step 3 (the menu): before: the check is not in this run" in text


def test_problems_alike_are_one_line_with_their_sizes(tmp_path):
    rows = [_v(selector=f"#step-{i} > td:nth-of-type({i})", text=str(i)) for i in range(1, 5)]
    old = _sizes(tmp_path, "10", ["phone", "desktop"], _check(), group="a")
    now = _sizes(tmp_path, "11", ["phone", "desktop"], _check(*rows, _v()), group="b")
    text = format_comparison(compare_runs(old[0], now[0], stepper_root=tmp_path))
    assert "shop: 10 new problems of 2 kinds" in text
    assert text.count("[clipped-text]") == 2 and "10 new, 0 fixed" in text
    assert '#step-1 > td:nth-of-type(1) "1"  and 7 more like it' in text
    assert "the cart (step 1), phone 390x844@mobile; desktop 1440x900" in text


def test_the_reporter_saves_the_size_mark(tmp_path):
    from stepper.engine.reporter.run_report_reporter import RunReportReporter
    reporter = RunReportReporter(reports_base=str(tmp_path), test_name="shop")
    run = reporter.open()
    reporter.size_run = {"group": "a", "size": "phone", "row": 1}
    reporter.start_suite("shop")
    reporter.finish_suite()
    assert json.loads((run / "metadata.json").read_text())["size_run"]["size"] == "phone"


# ── search and AI readiness ───────────────────────────────────────────────────

def test_a_page_that_is_now_hidden_from_google_is_new(tmp_path):
    hidden = _v(rule="hidden-from-search", selector='meta[name="robots"]', text="noindex", detail="the page says noindex")
    old = _v(rule="canonical", selector='link[rel="canonical"]', text="", detail="the page has no canonical link")
    found = _pair(tmp_path, [_check(old, action="assert_seo")], [_check(old, hidden, action="assert_seo")])
    assert found["result"] == "new_problems" and _counts(found) == (1, 0, 1, 0)
    assert "the page says noindex" in format_comparison(found)


def test_one_crawler_let_in_and_another_blocked_are_two_changes(tmp_path):
    def blocked(name):
        return _check(_v(rule="crawler-blocked", selector=f"robots.txt: {name}", text="Disallow: /"),
                      action="assert_ai_ready")
    assert _counts(_pair(tmp_path, [blocked("PerplexityBot")], [blocked("OAI-SearchBot")])) == (1, 1, 0, 0)


def test_new_advice_is_not_a_new_problem(tmp_path):
    before, after = _check(action="assert_seo"), _check(action="assert_seo")
    after["output"]["advice"] = [_v(rule="description")]
    assert _pair(tmp_path, [before], [after])["result"] == "clean"
