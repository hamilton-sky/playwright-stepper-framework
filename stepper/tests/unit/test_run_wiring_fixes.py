"""
Four wiring bugs the structure review found in the run pipeline.

B1  `run <db workflow> --data rows.json` failed with "Unknown domain: 'db'":
    run_data_rows asked for the domain before any site had registered it.
B4  The site came from the first path part named `sites`, so a checkout under
    ~/sites/<repo>/ was taken for a site called <repo>.
B5  A workflow with no top-level "domain" key was always web, so a db-only
    workflow that left the key out launched a browser.
    Session saving read two hard-coded sets in main.py; a site and its login
    actions now say so themselves.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from stepper.bootstrap import pipeline as main
from stepper.bootstrap.pipeline import RunConfig

REPO = Path(__file__).resolve().parents[3]


# ── B1 ────────────────────────────────────────────────────────────────────────

def test_data_rows_run_of_a_db_workflow_finds_its_domain(tmp_path, monkeypatch):
    monkeypatch.setenv("STEPPER_DB_PATH", str(tmp_path / "rows.sqlite"))
    workflow = next(REPO.glob("stepper/*/db/workflows/db_smoke.json"))
    cfg = RunConfig(workflow_path=str(workflow), headless=True)

    results = asyncio.run(main.run_data_rows(cfg, [{"row": 1}], {}))

    assert results, "no step ran"
    assert all(r.status != "failed" for r in results), [r.error for r in results]


# ── B4 ────────────────────────────────────────────────────────────────────────

def test_a_parent_folder_named_sites_is_not_a_site():
    path = "/home/me/sites/myrepo/stepper/sites/saucedemo/workflows/sd_happy_path.json"
    assert RunConfig(workflow_path=path).site == "saucedemo"


def test_a_sites_folder_outside_stepper_names_no_site():
    assert RunConfig(workflow_path="/tmp/sites/openlibrary/flow.json").site == "shared"  # nosec B108 - a path string the test never creates


# ── B5 ────────────────────────────────────────────────────────────────────────

def _write(tmp_path, body: dict) -> str:
    path = tmp_path / "flow.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return str(path)


def test_undeclared_domain_is_inferred_from_the_steps(tmp_path):
    path = _write(tmp_path, {"steps": [
        {"action": "noop_set", "description": "set", "extra": {"key": "a", "value": 1}},
    ]})
    report = main.plan_report(RunConfig(workflow_path=path))
    assert report.domains == ["noop"]


def test_a_top_level_domain_key_is_no_longer_read(tmp_path):
    """
    The key went stale whenever a flow's work moved to another domain, and
    opened a session nothing used. The steps decide; validate warns on the key.
    """
    path = _write(tmp_path, {"domain": "web", "steps": [
        {"action": "noop_set", "description": "set", "extra": {"key": "a", "value": 1}},
    ]})
    report = main.plan_report(RunConfig(workflow_path=path))
    assert report.domains == ["noop"]


def test_the_primary_domain_is_the_first_step_s(tmp_path):
    from stepper.engine.catalog import full_registry
    from stepper.engine.utils import dict_to_step_config
    steps = [dict_to_step_config(d) for d in (
        {"action": "load_test_data", "description": "any", "extra": {"path": "x"}},
        {"action": "db_execute", "description": "db", "extra": {"sql": "SELECT 1"}},
        {"action": "navigate", "description": "web", "url": "about:blank"},
    )]
    assert main.primary_domain(RunConfig(task="x"), steps, full_registry()) == "db"


# ── session saving is declared, not listed ────────────────────────────────────

def test_login_actions_declare_that_they_establish_a_session(tmp_path):
    registry = main.build_action_registry(
        RunConfig(task="x"), main.build_settings(RunConfig(task="x")), tmp_path)
    for name in ("ol_ensure_login", "sd_login", "ensure_login"):
        assert registry.create(name).establishes_session, name
    assert not registry.create("click").establishes_session


@pytest.mark.parametrize("site,expected", [
    ("openlibrary", True), ("saucedemo", False), ("shared", False), ("no_such_site", False),
])
def test_site_persistence_comes_from_the_site_package(site, expected):
    assert main._site_persists_session(site) is expected
