"""
The checks `validate` gained after running a flow in every domain.

Each one is something an agent-built flow got wrong, or could have, that the
validator let through and the run then refused: a mac element given as text,
a lower-case http method, a path without its leading slash, two SQL statements
in one step, a write action inside `parallel`, a misspelled `when`.
"""
from __future__ import annotations

import pytest

from stepper import agent_api
from stepper.book import book, chapter_ids
from stepper.domains.db.actions import statements_in
from stepper.engine.catalog import build_catalog, full_registry
from stepper.engine.flowcheck import check_flow
from stepper.engine.params import Param
from stepper.engine.planner.validator import PlanValidationError, PlanValidator
from stepper.engine.utils import dict_to_step_config


@pytest.fixture(scope="module")
def registry():
    return full_registry()


def _codes(step, registry):
    return [(i.code, i.severity) for i in check_flow({"steps": [step]}, registry)]


def _step(action, extra=None, **top):
    step = {"action": action, "description": "d", **top}
    if extra is not None:
        step["extra"] = extra
    return step


# ── param types and rules ─────────────────────────────────────────────────────

def test_mac_click_takes_its_element_as_text_or_object(registry):
    assert _codes(_step("mac_click", {"element": "Send"}), registry) == []
    assert _codes(_step("mac_click", {"element": {"text": "Send"}}), registry) == []


def test_mac_click_needs_somewhere_to_aim(registry):
    assert ("missing_one_of", "error") in _codes(_step("mac_click", {"app": "Mail"}), registry)


def test_http_method_is_case_insensitive_like_the_runtime(registry):
    for method in ("get", "Post", " DELETE "):
        assert _codes(_step("http_request", {"method": method, "path": "/x"}), registry) == []
    assert ("bad_enum", "error") in _codes(
        _step("http_request", {"method": "FETCH", "path": "/x"}), registry)


@pytest.mark.parametrize("path", ["todos", "/a b", "/tab\there"])
def test_http_path_must_be_one_the_runtime_sends(registry, path):
    assert ("bad_value", "error") in _codes(
        _step("http_request", {"method": "GET", "path": path}), registry)


def test_a_reference_skips_the_rule(registry):
    assert _codes(_step("http_request", {"method": "GET", "path": "{{p}}"}), registry) == []


def test_two_sql_statements_in_one_step_are_an_error(registry):
    bad = _step("db_execute", {"sql": "CREATE TABLE a(x); INSERT INTO a VALUES (1)"})
    assert ("bad_value", "error") in _codes(bad, registry)
    assert _codes(_step("db_execute", {"sql": "INSERT INTO a VALUES (';')"}), registry) == []


@pytest.mark.parametrize("sql,n", [
    ("SELECT 1", 1), ("SELECT 1;", 1), ("SELECT 1; SELECT 2", 2),
    ("SELECT ';' FROM t", 1), ("SELECT 'it''s; ok'", 1), ("SELECT 1; -- x; y", 1),
    ("SELECT 1 /* a; b */", 1), ('SELECT "a;b" FROM t', 1), ("SELECT [a;b] FROM t", 1),
])
def test_statements_are_counted_the_way_sqlite_splits_them(sql, n):
    assert statements_in(sql) == n


def test_assert_count_without_a_count_is_a_warning_not_an_error(registry):
    codes = _codes(_step("db_assert_count", {"sql": "SELECT * FROM t", "expected": 1}), registry)
    assert codes == [("bad_value", "warning")]
    assert agent_api.validate_flow({"steps": [_step(
        "db_assert_count", {"sql": "SELECT * FROM t", "expected": 1})]})["ok"]


def test_run_script_must_be_confirmed_with_true(registry):
    assert ("bad_enum", "error") in _codes(
        _step("mac_run_script", {"script": "beep", "confirm": False}), registry)
    assert _codes(_step("mac_run_script", {"script": "beep", "confirm": True}), registry) == []


def test_enum_messages_are_written_in_json(registry):
    issues = check_flow({"steps": [_step("mac_run_script", {"script": "x", "confirm": False})]},
                        registry)
    assert "must be one of true; got false" in issues[0].message


def test_a_rule_without_words_is_refused():
    with pytest.raises(ValueError):
        Param("p", "text", rule=lambda v: None)


def test_rules_reach_the_book_and_the_catalog():
    block = build_catalog()["blocks"]["http_request"]
    path = next(p for p in block["params"] if p["name"] == "path")
    assert path["rule"].startswith("start with /")
    assert "Must start with /" in book("http_request")


# ── extra and suggestions ─────────────────────────────────────────────────────

def test_a_non_object_extra_is_one_bad_type_not_every_param_missing(registry):
    assert _codes(_step("db_assert_count", "SELECT 1"), registry) == [("bad_type", "error")]


def test_the_validator_agrees_on_a_non_object_sub_step_extra(registry):
    step = dict_to_step_config(_step("for_each_item", {"steps": [
        _step("db_assert_count", "SELECT 1")]}))
    with pytest.raises(PlanValidationError, match="extra must be an object"):
        PlanValidator.validate([step], registry)


def test_a_misspelled_param_suggests_the_canonical_name(registry):
    issues = check_flow({"steps": [_step("sd_checkout", {"zip_code": "1"})]}, registry)
    assert issues[0].did_you_mean == ["zip"]
    assert issues[0].fix == "use 'zip'"


def test_type_fix_reads_as_a_sentence(registry):
    issues = check_flow({"steps": [_step("db_assert_count", {"sql": "SELECT COUNT(*) FROM t",
                                                             "expected": [1]})]}, registry)
    assert issues[0].fix == "give a value of type int"


# ── parallel ──────────────────────────────────────────────────────────────────

def test_parallel_refuses_a_write_action(registry):
    flow = {"steps": [_step("parallel", {"steps": [
        _step("click", element={"text": "Go"})]})]}
    assert [i.code for i in check_flow(flow, registry)] == ["not_allowed_here"]


def test_parallel_refuses_another_domain(registry):
    flow = {"steps": [_step("parallel", {"steps": [
        _step("db_query", {"sql": "SELECT 1", "store_as": "n"})]})]}
    issues = check_flow(flow, registry)
    assert [i.code for i in issues] == ["not_allowed_here"]
    assert "domain 'db'" in issues[0].message


def test_parallel_accepts_read_only_web_steps(registry):
    flow = {"steps": [_step("parallel", {"steps": [
        _step("assert_visible", element={"text": "Go"})]})]}
    assert check_flow(flow, registry) == []


def test_plan_validator_refuses_what_parallel_refuses(registry):
    step = dict_to_step_config(_step("parallel", {"steps": [
        _step("click", element={"text": "Go"})]}))
    with pytest.raises(PlanValidationError, match="read-only"):
        PlanValidator.validate([step], registry)


# ── when ──────────────────────────────────────────────────────────────────────

def test_a_misspelled_condition_is_caught_with_a_suggestion(registry):
    issues = check_flow({"steps": [_step("navigate", url="/", when={"url_contain": "/x"})]},
                        registry)
    assert [i.code for i in issues] == ["unknown_condition"]
    assert issues[0].did_you_mean == ["url_contains"]


def test_a_condition_in_a_sub_step_is_checked(registry):
    flow = {"steps": [_step("for_each_item", {"steps": [
        _step("noop_echo", {"key": "x"}, when={"context_key_exist": "k"})]})]}
    assert [i.code for i in check_flow(flow, registry)] == ["unknown_condition"]


def test_a_condition_from_an_unused_domain_says_why(registry):
    issues = check_flow({"steps": [_step("navigate", url="/",
                                         when={"db_row_exists": "SELECT 1"})]}, registry)
    assert "db-domain condition" in issues[0].message


def test_a_near_miss_from_an_unused_domain_is_named(registry):
    issues = check_flow({"steps": [_step("noop_echo", {"key": "k"},
                                         when={"url_contain": "/x"})]}, registry)
    assert issues[0].did_you_mean == ["url_contains"]
    assert "web-domain condition" in issues[0].message


def test_a_condition_from_a_used_domain_is_fine(registry):
    flow = {"steps": [
        _step("db_execute", {"sql": "CREATE TABLE t(x)"}),
        _step("navigate", url="/", when={"all": [{"db_row_exists": "SELECT 1 FROM t"},
                                                 {"url_contains": "/"}]}),
    ]}
    assert check_flow(flow, registry) == []


def test_a_string_when_is_refused_everywhere(registry):
    assert _codes(_step("navigate", url="/", when="ready"), registry) == [("bad_type", "error")]
    step = dict_to_step_config(_step("navigate", url="/", when="ready"))
    from stepper.engine.runner.when_eval import core_conditions
    with pytest.raises(PlanValidationError, match="when must be an object"):
        PlanValidator.validate([step], registry, conditions=core_conditions())


def test_every_condition_is_in_the_book():
    conditions = build_catalog()["conditions"]
    assert {"url_contains", "element_exists", "db_row_exists", "not", "all", "any"} <= set(conditions)
    assert all(c["doc"] for c in conditions.values())
    assert "conditions" in chapter_ids()
    chapter = book("conditions")
    for name in conditions:
        assert f"`{name}`" in chapter


# ── make_step and find_blocks ─────────────────────────────────────────────────

def test_make_step_stamps_sub_step_domains():
    made = agent_api.make_step("for_each_item", "each", {"steps": [
        {"action": "noop_echo", "description": "say", "extra": {"key": "x"}}]})
    assert made["step"]["extra"]["steps"][0]["domain"] == "noop"


def test_make_step_does_not_change_the_callers_extra():
    extra = {"steps": [{"action": "noop_echo", "description": "say", "extra": {"key": "x"}}]}
    agent_api.make_step("for_each_item", "each", extra)
    assert "domain" not in extra["steps"][0]


@pytest.mark.parametrize("query,first", [
    ("run sql query", "db_query"),
    ("create table insert row", "db_execute"),
    ("click a button", "click"),
    ("sd login", "sd_login"),
    ("log in to saucedemo", "sd_login"),
    ("check the status code", "http_assert_status"),
])
def test_find_blocks_puts_the_obvious_block_first(query, first):
    assert agent_api.find_blocks(query)["blocks"][0]["name"] == first


def test_find_blocks_keeps_one_apps_blocks_together():
    names = [b["name"] for b in agent_api.find_blocks("checkout cart login", limit=3)["blocks"]]
    assert all(n.startswith("sd_") for n in names), names


def test_find_blocks_ignores_filler_words():
    plain = [b["name"] for b in agent_api.find_blocks("login")["blocks"]]
    assert [b["name"] for b in agent_api.find_blocks("the login, then")["blocks"]] == plain
