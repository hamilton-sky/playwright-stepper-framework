"""
Pins the layout the runner discovers, so moving a folder cannot shrink it silently.

Several checks in this suite used to glob ``stepper/sites/*`` and assert only
that they found *something* ("> 10 glue files", "no workflow directories
found"). Move half the folders elsewhere and those still pass — while the moved
folders stop being registered, listed and checked. These tests name what must be
found, so a move that loses a component fails here first.

When you add or remove a site, domain or workflow, update the sets below.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from stepper.bootstrap import discovery

STEPPER = Path(__file__).resolve().parents[2]

#: Every folder that plugs into the runner.
EXPECTED_COMPONENTS = {
    "_noop", "db", "http", "mac",
    "openlibrary", "pathly", "phptravels", "saucedemo", "ti",
}

#: The action prefix each component's actions carry.
EXPECTED_PREFIXES = {
    "noop_", "db_", "http_", "mac_",
    "ol_", "pathly_", "pt_", "sd_", "ti_",
}

EXPECTED_WORKFLOW_COUNT = 31


def test_every_component_is_discovered():
    found = {c.name for c in discovery.components(STEPPER)}
    assert found == EXPECTED_COMPONENTS


def test_every_component_registers():
    found = {c.name for c in discovery.registered_components(STEPPER)}
    assert found == EXPECTED_COMPONENTS


def test_every_prefix_reaches_the_registry():
    from stepper.bootstrap.infra import register_all_sites
    from stepper.engine.actions.factory import build_default_registry

    registry = build_default_registry()
    register_all_sites(registry, STEPPER)
    names = set(registry.names())
    missing = {p for p in EXPECTED_PREFIXES if not any(n.startswith(p) for n in names)}
    assert not missing, f"no registered action carries {sorted(missing)}"


def test_the_workflow_count_is_exact():
    assert len(discovery.workflow_files(STEPPER)) == EXPECTED_WORKFLOW_COUNT


def test_workflow_names_are_unique():
    stems = [p.stem for p in discovery.workflow_files(STEPPER)]
    assert len(stems) == len(set(stems)), "two workflows share a name; `run <name>` would refuse"


@pytest.mark.parametrize("component", sorted(EXPECTED_COMPONENTS))
def test_a_workflow_belongs_to_the_folder_it_is_in(component):
    workflows = [p for p in discovery.workflow_files(STEPPER) if p.parent.parent.name == component]
    if not workflows:
        pytest.skip(f"{component} ships no workflow")
    assert discovery.site_of(str(workflows[0])) == component


@pytest.mark.xfail(strict=True, reason="poms/openLibrary and poms/phpTravels: renamed in the next commit")
def test_folder_names_are_lowercase():
    """`poms/openLibrary` once forced a case-insensitive lookup between the two trees."""
    root = STEPPER.parent
    upper = [
        str(p.relative_to(root))
        for base in (root / "poms", *(STEPPER / r for r in discovery.COMPONENT_ROOTS))
        for p in base.iterdir()
        if p.is_dir() and p.name != "__pycache__" and p.name != p.name.lower()
    ]
    assert not upper, f"folder names must be lowercase: {upper}"
