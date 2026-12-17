"""
The flow-building surface: catalog, flowcheck, book, agent API, MCP server.

Everything an agent reads about the blocks is generated from the registry, and
everything it writes is checked against the same declarations. These tests pin
both halves, and that no part of it imports Playwright.
"""
from __future__ import annotations

import json
import subprocess  # nosec B404 - the test starts child processes with argv lists
import sys
from pathlib import Path

import pytest

from stepper import agent_api
from stepper.book import UnknownChapter, book, chapter_ids, recipes
from stepper.engine.catalog import build_catalog, full_registry, json_schema, prompt_block
from stepper.engine.flowcheck import check_flow

_ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def catalog():
    return build_catalog()


@pytest.fixture(scope="module")
def registry():
    return full_registry()


# ── catalog ───────────────────────────────────────────────────────────────────

def test_the_catalog_lists_every_registered_action(catalog, registry):
    listed = set(catalog["blocks"]) | {a for b in catalog["blocks"].values() for a in b["aliases"]}
    assert listed == set(registry.names())


def test_every_block_is_grouped_under_its_domain(catalog):
    for name, b in catalog["blocks"].items():
        assert name in catalog["domains"][b["domain"] or "any"]["blocks"]


def test_site_blocks_take_no_element(catalog):
    for b in catalog["blocks"].values():
        if b["kind"] in ("site", "domain"):
            assert "element" not in b["fields"], b["name"]


def test_every_example_validates(catalog, registry):
    for b in catalog["blocks"].values():
        if "example" in b:
            issues = check_flow({"steps": [b["example"]]}, registry)
            assert not [i for i in issues if i.severity == "error"], (b["name"], issues)


def test_the_json_schema_accepts_every_shipped_workflow():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json_schema()
    for path in sorted(_ROOT.glob("stepper/**/workflows/*.json")):
        jsonschema.validate(json.loads(path.read_text()), schema)


def test_the_planner_prompt_names_every_block(catalog):
    from stepper.engine.planner.planner import system_prompt
    prompt = system_prompt()
    for name in catalog["blocks"]:
        assert f"- {name}:" in prompt
    assert "sd_checkout" in prompt and "db_query" in prompt


def test_the_prompt_can_be_narrowed_to_a_domain():
    narrowed = prompt_block(domains={"db"})
    assert "db_query" in narrowed and "sd_login" not in narrowed


def test_building_the_catalog_imports_no_playwright():
    code = ("import sys; from stepper.engine.catalog import build_catalog; build_catalog(); "
            "from stepper import agent_api; agent_api.find_blocks('login'); "
            "print('playwright' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], cwd=_ROOT, capture_output=True,  # nosec B603 - sys.executable or a fixed tool, fixed argv, no shell
                         text=True, timeout=120)
    assert out.stdout.strip() == "False", out.stderr


# ── flowcheck ─────────────────────────────────────────────────────────────────

def _codes(flow, registry):
    return [(i.code, i.path) for i in check_flow(flow, registry)]


def test_every_shipped_workflow_has_no_errors(registry):
    for path in sorted(_ROOT.glob("stepper/**/workflows/*.json")):
        issues = check_flow(json.loads(path.read_text()), registry)
        assert not issues, (path.name, [i.to_dict() for i in issues])


@pytest.mark.parametrize("step, code", [
    ({"action": "sd_checkout", "description": "d", "extra": {"zip_cod": "1"}}, "unknown_param"),
    ({"action": "db_query", "description": "d", "extra": {"sql": "SELECT 1"}}, "missing_param"),
    ({"action": "assert_count", "description": "d", "extra": {"selectors": ["a"]}},
     "missing_one_of"),
    ({"action": "sd_sort_products", "description": "d", "extra": {"sort": "up"}}, "bad_enum"),
    ({"action": "db_assert_count", "description": "d",
      "extra": {"sql": "SELECT 1", "expected": "many"}}, "bad_type"),
    ({"action": "sd_login", "description": "d", "element": {"css": "#u"}},
     "element_not_accepted"),
    ({"action": "sd_login", "description": "d", "extra": {"css": "#u"}}, "selector_in_flow"),
    ({"action": "db_execute", "domain": "web", "description": "d",
      "extra": {"sql": "SELECT 1"}}, "domain_mismatch"),
    ({"action": "click", "description": "d", "elemnt": {}, "extra": {}}, "unknown_field"),
    ({"action": "clik", "description": "d"}, "unknown_action"),
    ({"action": "click"}, "missing_description"),
])
def test_each_problem_has_its_code(step, code, registry):
    assert code in [c for c, _ in _codes({"steps": [step]}, registry)]


def test_a_reference_is_accepted_for_any_type(registry):
    flow = {"steps": [{"action": "db_assert_count", "description": "d",
                       "extra": {"sql": "SELECT COUNT(*) FROM t", "expected": "{{n}}"}}]}
    assert check_flow(flow, registry) == []


def test_an_alias_is_a_declared_param(registry):
    flow = {"steps": [{"action": "sd_checkout", "description": "d",
                       "extra": {"postal_code": "1"}}]}
    assert check_flow(flow, registry) == []


def test_sub_steps_are_checked_with_their_paths(registry):
    flow = {"steps": [{"action": "for_each_item", "description": "loop", "extra": {
        "steps": [{"action": "fill", "description": "t", "extra": {"press_entr": True}}]}}]}
    assert ("unknown_param", "steps[0].extra.steps[0].extra.press_entr") in _codes(flow, registry)


def test_the_top_level_domain_is_only_a_warning(registry):
    issues = check_flow({"domain": "web", "steps": [
        {"action": "noop_set", "description": "d", "extra": {"key": "k"}}]}, registry)
    assert [(i.code, i.severity) for i in issues] == [("deprecated_domain_key", "warning")]


def test_plan_validator_reports_param_errors_in_its_own_format(registry):
    from stepper.engine.planner.validator import PlanValidationError, PlanValidator
    from stepper.engine.utils import dict_to_step_config
    steps = [dict_to_step_config({"action": "sd_checkout", "description": "co",
                                  "extra": {"zip_cod": "1"}})]
    with pytest.raises(PlanValidationError, match=r"Step 1 \(co\): sd_checkout has no param"):
        PlanValidator.validate(steps, registry)


# ── book ──────────────────────────────────────────────────────────────────────

def test_every_chapter_renders(catalog):
    for cid in chapter_ids(catalog):
        assert book(cid).startswith("#"), cid


def test_a_bare_block_name_is_a_chapter():
    assert book("sd_checkout") == book("block/sd_checkout")
    assert "`zip`" in book("sd_checkout") and "postal_code" in book("sd_checkout")


def test_an_alias_opens_its_block():
    assert book("collect_items").startswith("# ol_collect_books")


def test_an_unknown_chapter_suggests():
    with pytest.raises(UnknownChapter, match="block/sd_checkout"):
        book("block/sd_chekout")


def test_every_recipe_validates(registry):
    assert recipes()
    for name, recipe in recipes().items():
        flow = {k: v for k, v in recipe.items() if k != "use_when"}
        issues = check_flow(flow, registry)
        assert not issues, (name, [i.to_dict() for i in issues])


def test_the_contents_counts_the_blocks(catalog):
    assert f"{len(catalog['blocks'])} blocks" in book()


# ── agent API ─────────────────────────────────────────────────────────────────

def test_find_blocks_ranks_by_name_and_summary():
    names = [b["name"] for b in agent_api.find_blocks("checkout")["blocks"]]
    assert names[0] == "sd_checkout"


def test_find_blocks_narrows_to_a_domain():
    found = agent_api.find_blocks(domain="http")
    assert {b["name"] for b in found["blocks"]} == {
        "http_request", "http_assert_status", "http_assert_json", "http_store"}


def test_find_blocks_reports_an_unknown_domain():
    assert agent_api.find_blocks(domain="ftp")["error"]


def test_make_step_writes_the_domain_and_reports_issues():
    made = agent_api.make_step("db_query", "read it", {"sql": "SELECT 1"})
    assert made["step"]["domain"] == "db"
    assert list(made["step"])[:2] == ["action", "domain"]
    assert not made["ok"]
    assert made["issues"][0]["code"] == "missing_param"
    assert made["issues"][0]["path"] == "step.extra.store_as"


def test_make_step_leaves_an_any_domain_block_unlabelled():
    made = agent_api.make_step("load_test_data", "load", {"path": "x.json"})
    assert made["ok"] and "domain" not in made["step"]


def test_validate_flow_takes_json_text():
    assert agent_api.validate_flow("not json")["errors"][0]["code"] == "not_json"
    ok = agent_api.validate_flow(json.dumps({"steps": [
        {"action": "noop_set", "description": "d", "extra": {"key": "k"}}]}))
    assert ok["ok"] and ok["domains"] == ["noop"]


def test_validate_flow_lists_domains_first_used_first():
    flow = recipes()["mixed_web_db"]
    assert agent_api.validate_flow(flow)["domains"] == ["web", "db"]


@pytest.fixture
def scratch_root(tmp_path):
    """A stepper root whose noop component is a copy, so save_flow writes there."""
    import shutil
    root = tmp_path / "stepper"
    for sub in ("domains/noop", "sites/saucedemo"):
        shutil.copytree(_ROOT / "stepper" / sub, root / sub,
                        ignore=shutil.ignore_patterns("__pycache__", "fixtures"))
    return root


def test_save_flow_writes_domains_and_refuses_to_overwrite(scratch_root):
    flow = {"description": "try", "steps": [
        {"action": "noop_set", "description": "set", "extra": {"key": "k", "value": 1}}]}
    saved = agent_api.save_flow(flow, "noop_try", stepper_root=scratch_root)
    assert saved["saved"], saved
    written = json.loads(Path(saved["path"]).read_text())
    assert written["steps"][0]["domain"] == "noop"
    assert Path(saved["path"]).parent == scratch_root / "domains" / "noop" / "workflows"

    again = agent_api.save_flow(flow, "noop_try", stepper_root=scratch_root)
    assert not again["saved"] and "replace" in again["error"]
    assert agent_api.save_flow(flow, "noop_try", replace=True,
                               stepper_root=scratch_root)["saved"]


def test_save_flow_refuses_an_invalid_flow(scratch_root):
    bad = {"steps": [{"action": "noop_set", "description": "d", "extra": {"ke": "k"}}]}
    saved = agent_api.save_flow(bad, "noop_bad", stepper_root=scratch_root)
    assert not saved["saved"] and saved["errors"][0]["code"] == "unknown_param"
    assert not (scratch_root / "domains/noop/workflows/noop_bad.json").exists()


def test_save_flow_refuses_a_name_another_component_uses(scratch_root):
    flow = {"steps": [{"action": "noop_set", "description": "d", "extra": {"key": "k"}}]}
    saved = agent_api.save_flow(flow, "sd_happy_path", stepper_root=scratch_root)
    assert not saved["saved"] and "already named" in saved["error"]


def test_save_flow_needs_a_component_for_engine_only_flows(scratch_root):
    flow = {"steps": [{"action": "navigate", "description": "d", "url": "about:blank"}]}
    saved = agent_api.save_flow(flow, "just_engine", stepper_root=scratch_root)
    assert not saved["saved"] and "component" in saved["error"]


def test_save_flow_refuses_a_bad_name(scratch_root):
    flow = {"steps": [{"action": "noop_set", "description": "d", "extra": {"key": "k"}}]}
    assert not agent_api.save_flow(flow, "../evil", stepper_root=scratch_root)["saved"]


# ── MCP server ────────────────────────────────────────────────────────────────

def test_the_mcp_server_lists_its_eleven_tools():
    pytest.importorskip("mcp")
    import asyncio
    from stepper.mcp_server import build_server

    async def names():
        return sorted(t.name for t in await build_server().list_tools())
    assert asyncio.run(names()) == sorted(
        ["book", "find_blocks", "make_step", "validate_flow", "save_flow",
         "list_flows", "read_flow", "run_flow", "list_runs", "read_run", "view_screenshot"])


def test_the_db_recipe_runs_against_sqlite():
    """
    Shape is not enough: the first version of this recipe validated and then
    failed at run time, because db_assert_count reads a COUNT(*), not rows.
    Run every db step of the recipe against a real in-memory database.
    """
    import sqlite3
    conn = sqlite3.connect(":memory:")
    variables = {"title": "Dune"}
    for step in recipes()["db_seed_and_assert"]["steps"]:
        extra = step["extra"]
        params = [variables.get(p[2:-2], p) if isinstance(p, str) and p.startswith("{{") else p
                  for p in extra.get("params", [])]
        row = conn.execute(extra["sql"], params).fetchone()
        if step["action"] == "db_assert_count":
            assert int(row[0]) == extra["expected"]
