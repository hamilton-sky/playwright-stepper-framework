"""
bootstrap/discovery.py — where sites, domains and their workflows live on disk.

Every caller that used to glob ``sites/*/...`` for itself goes through here:
action registration, ``list``, ``actions``, workflow lookup by name, the run's
site and its artifacts directory. Six hand-written globs meant a folder moved
out of ``sites/`` simply stopped being registered, listed or checked, with no
test failing — the layout test in ``test_layout_pinned.py`` and this module
exist so that a move is one edit here.

A *component* is one folder that plugs into the runner: a domain under
``stepper/domains/`` (a kind of session with its own actions: db, http, mac,
noop) or a site under ``stepper/sites/`` (a web app with glue and workflows).
Each is found by having a ``register.py`` or a ``workflows/`` folder. Domains
register first, so a site's actions can rely on its domain existing.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from pathlib import Path

#: The folders under ``stepper/`` that hold components, in registration order.
COMPONENT_ROOTS: tuple[str, ...] = ("domains", "sites")

#: What a workflow outside every component belongs to.
SHARED = "shared"


@dataclass(frozen=True)
class Component:
    root: str            # "domains" or "sites"
    name: str            # "saucedemo", "noop"
    path: Path           # .../stepper/sites/saucedemo
    base: str = "stepper"   # "stepper_project" for one in the user's project folder
    code: bool = True       # False: a project overlay of a shipped name, flows only

    @property
    def package(self) -> str:
        return f"{self.base}.{self.root}.{self.name}"

    @property
    def in_project(self) -> bool:
        return self.base != "stepper"

    @property
    def register_module(self) -> str:
        return f"{self.package}.register"

    @property
    def has_register(self) -> bool:
        return self.code and (self.path / "register.py").is_file()

    @property
    def action_files(self) -> list[Path]:
        """
        The modules that declare this component's actions: a site's
        ``pages/*.py`` glue, or a domain's single ``actions.py``.
        """
        files = sorted(p for p in (self.path / "pages").glob("*.py") if p.name != "__init__.py")
        if (self.path / "actions.py").is_file():
            files.append(self.path / "actions.py")
        return files


def _scan(top: Path, base: str) -> list[Component]:
    found: list[Component] = []
    for root in COMPONENT_ROOTS:
        folder = top / root
        if not folder.is_dir():
            continue
        for path in sorted(p for p in folder.iterdir() if p.is_dir()):
            if (path / "register.py").is_file() or (path / "workflows").is_dir():
                found.append(Component(root=root, name=path.name, path=path, base=base))
    return found


def components(stepper_root: Path) -> list[Component]:
    """
    Every site and domain folder, sorted within each root: the package's, then
    the project folder's (see bootstrap/project.py). A project folder named
    like a shipped one (sites/saucedemo/workflows/) adds flows to it; only a
    new name may bring its own register.py.
    """
    from stepper.bootstrap import project

    found = _scan(stepper_root, "stepper")
    if project.uses_package_root(stepper_root):
        home = project.mount()
        if home is not None:
            shipped = {c.name for c in found}
            for comp in _scan(home, project.PROJECT_PACKAGE):
                if comp.name in shipped:
                    if comp.has_register:
                        import logging
                        logging.getLogger(__name__).warning(
                            "%s: a project folder may not reuse the shipped name %r for "
                            "its own code; its workflows are used, its register.py is not",
                            comp.path, comp.name)
                    comp = Component(root=comp.root, name=comp.name, path=comp.path,
                                     base=comp.base, code=False)
                found.append(comp)
    return found


def registered_components(stepper_root: Path) -> list[Component]:
    """The components that register actions, in the order they must register."""
    return [c for c in components(stepper_root) if c.has_register]


def import_register(component: Component):
    """Import a component's register module."""
    return importlib.import_module(component.register_module)


def workflow_files(stepper_root: Path, stem: str = "*") -> list[Path]:
    """Every workflow JSON (or those named ``stem``) across all components."""
    found: list[Path] = []
    for component in components(stepper_root):
        found.extend(sorted((component.path / "workflows").glob(f"{stem}.json")))
    return found


def component_dir(stepper_root: Path, name: str) -> Path:
    """The folder of the component called ``name``; under ``sites/`` if there is none."""
    for component in components(stepper_root):
        if component.name == name:
            return component.path
    return stepper_root / "sites" / name


def site_of(workflow_path: str | None) -> str:
    """
    The component a workflow lives in, or ``'shared'`` if it is in none.

    Only a ``stepper/<root>/<name>`` triple counts, read from the right.
    Matching the first part named ``sites`` anywhere in the path took a
    checkout under ``~/sites/myrepo/`` to be site ``myrepo`` — wrong config,
    wrong artifacts, and another site's saved login.
    """
    if not workflow_path:
        return SHARED
    from stepper.bootstrap import project
    resolved = Path(workflow_path).resolve()
    home = project.find_project()
    if home is not None and resolved.is_relative_to(home):
        rel = resolved.relative_to(home).parts
        if len(rel) >= 3 and rel[0] in COMPONENT_ROOTS:
            return rel[1]
    parts = resolved.parts
    for i in range(len(parts) - 2, 0, -1):
        if parts[i] in COMPONENT_ROOTS and parts[i - 1] == "stepper":
            return parts[i + 1]
    return SHARED
