"""
The structure review moved modules; the old import paths work for one release.

Each old path must give back the *same* object, not a copy: a copied module
would hold its own state (the glue driver factory, the domain registry) and a
copied domain register.py would register its domain a second time.
"""
from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from stepper.bootstrap import discovery

STEPPER = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("old,new", [
    ("stepper.bootstrap.session",            "stepper.domains.web.session"),
    ("stepper.engine.browser.anti_detection", "stepper.domains.web.anti_detection"),
    ("stepper.engine.browser.conditions",     "stepper.domains.web.conditions"),
    ("stepper.engine.pages.glue_action",      "stepper.engine.glue.glue_action"),
    ("stepper.engine.pages.base_page_module", "stepper.engine.glue.base_page_module"),
    ("stepper.sites.db.config",               "stepper.domains.db.config"),
    ("stepper.sites.db.pages.db_page",        "stepper.domains.db.actions"),
    ("stepper.sites.http.session",            "stepper.domains.http.session"),
    ("stepper.sites.mac.pages.mac_page",      "stepper.domains.mac.actions"),
    ("stepper.sites._noop.register",          "stepper.domains.noop.register"),
])
def test_an_old_module_path_is_the_new_module(old, new):
    assert importlib.import_module(old) is importlib.import_module(new)


def test_old_names_still_resolve():
    from stepper.bootstrap.infra import launch_browser, browser_preflight
    from stepper.bootstrap.session import Domain, register_domain
    from stepper.domains.web import launch
    from stepper.engine import domain
    from stepper.engine.runner.hooks import default_web_hooks
    from stepper.domains.web import hooks
    from stepper.sites.db.pages.db_page import DbPage
    from stepper.domains.db.actions import DbActions

    assert launch_browser is launch.launch_browser
    assert browser_preflight is launch.browser_preflight
    assert Domain is domain.Domain and register_domain is domain.register_domain
    assert default_web_hooks is hooks.default_web_hooks
    assert DbPage is DbActions


def test_the_old_folders_are_not_components():
    """No folder is left at stepper/sites/db, so nothing registers it twice."""
    roots = {c.name: c.root for c in discovery.components(STEPPER)}
    for name in ("db", "http", "mac", "noop"):
        assert roots[name] == "domains"
    assert "_noop" not in roots


def test_the_engine_does_not_import_a_domain():
    """engine/ is the contract; domains plug into it, never the reverse."""
    import ast

    # The one-release alias stubs, and runner/hooks.py's lazy __getattr__ for
    # the three web hooks that left it.
    shims = {"browser/anti_detection.py", "browser/conditions.py",
             "pages/glue_action.py", "pages/base_page_module.py", "runner/hooks.py"}
    offenders = []
    for path in sorted((STEPPER / "engine").rglob("*.py")):
        rel = path.relative_to(STEPPER / "engine").as_posix()
        if "__pycache__" in path.parts or rel in shims:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            module = getattr(node, "module", None) if isinstance(node, ast.ImportFrom) else None
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            for m in filter(None, [module, *names]):
                if m.startswith(("stepper.domains", "stepper.sites")):
                    offenders.append(f"{path.relative_to(STEPPER)}: {m}")
    assert not offenders, offenders
