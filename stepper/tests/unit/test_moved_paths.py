"""
The structure review moved modules. The old import paths worked for one
release as aliases of the new modules and are now removed (phase G).
"""
from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from stepper.bootstrap import discovery

STEPPER = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("old", [
    "stepper.bootstrap.session",
    "stepper.engine.browser.anti_detection",
    "stepper.engine.browser.conditions",
    "stepper.engine.pages",
    "stepper.engine.pages.glue_action",
    "stepper.sites.db.config",
    "stepper.sites.http.session",
    "stepper.sites.mac.pages.mac_page",
    "stepper.sites._noop.register",
])
def test_an_old_module_path_is_gone(old):
    """The one-release aliases are removed: an old path fails loudly, not quietly."""
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module(old)


def test_old_re_exports_are_gone():
    from stepper.bootstrap import infra
    from stepper.engine.runner import hooks
    from stepper.domains.db import actions

    assert not hasattr(infra, "launch_browser")
    assert not hasattr(hooks, "default_web_hooks")
    assert not hasattr(actions, "DbPage")


def test_the_old_folders_are_not_components():
    """No folder is left at stepper/sites/db, so nothing registers it twice."""
    roots = {c.name: c.root for c in discovery.components(STEPPER)}
    for name in ("db", "http", "mac", "noop"):
        assert roots[name] == "domains"
    assert "_noop" not in roots


def test_the_engine_does_not_import_a_domain():
    """engine/ is the contract; domains plug into it, never the reverse."""
    import ast

    offenders = []
    for path in sorted((STEPPER / "engine").rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            module = getattr(node, "module", None) if isinstance(node, ast.ImportFrom) else None
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            for m in filter(None, [module, *names]):
                if m.startswith(("stepper.domains", "stepper.sites")):
                    offenders.append(f"{path.relative_to(STEPPER)}: {m}")
    assert not offenders, offenders
