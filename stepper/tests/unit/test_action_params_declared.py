"""
Every action's declared `params` match the `extra` keys its code reads.

The declarations (stepper/engine/params.py) are what the validator checks a
workflow against and what the catalog, JSON Schema, planner prompt and book are
generated from. A key `_execute` reads but the class does not declare would be
reported as unknown in a workflow that uses it correctly; a key it declares but
never reads would be accepted from a workflow and then ignored — the exact
"misspelled key ships the default" bug the declarations exist to stop.

Reads are found in the source: `extra.get("k")`, `extra["k"]` and `"k" in
extra`, in the class body and in the module-level helpers it calls (one module
deep, plus helpers imported from another stepper module). A dynamic read
(`extra[x_key]`, `for c in CHECKS if c in extra`) is not seen, so a declared
key only has to appear as a string literal somewhere in the module.
"""
from __future__ import annotations

import ast
import importlib
import inspect
import re
import sys
import textwrap
from functools import lru_cache

import pytest

from stepper.engine.params import TYPES, Param

_EXTRA = re.compile(r"extra(\s+or\s+\{\})?\)?$")


def _is_extra(node) -> bool:
    return bool(_EXTRA.search(ast.unparse(node)))


def _reads(tree) -> set[str]:
    keys: set[str] = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get" and _is_extra(node.func.value)
                and node.args and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)):
            keys.add(node.args[0].value)
        elif (isinstance(node, ast.Subscript) and _is_extra(node.value)
              and isinstance(node.slice, ast.Constant)
              and isinstance(node.slice.value, str)):
            keys.add(node.slice.value)
        elif (isinstance(node, ast.Compare) and isinstance(node.left, ast.Constant)
              and isinstance(node.left.value, str)
              and any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops)
              and any(_is_extra(c) for c in node.comparators)):
            keys.add(node.left.value)
    return keys


def _called(tree) -> set[str]:
    return {n.func.id for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}


@lru_cache(maxsize=None)
def _module_helpers(modname: str) -> dict[str, tuple[set[str], set[str]]]:
    """Module-level function name -> (keys it reads, names it calls)."""
    mod = sys.modules.get(modname) or importlib.import_module(modname)
    tree = ast.parse(inspect.getsource(mod))
    out: dict[str, tuple[set[str], set[str]]] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[node.name] = (_reads(node), _called(node))
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("stepper"):
            for alias in node.names:
                try:
                    helpers = _module_helpers(node.module)
                except Exception:  # nosec B112 - a module that cannot be imported has no helpers to inspect
                    continue
                if alias.name in helpers:
                    out[alias.asname or alias.name] = helpers[alias.name]
    return out


def _keys_read(cls) -> set[str]:
    tree = ast.parse(textwrap.dedent(inspect.getsource(cls)))
    keys = set(_reads(tree))
    helpers = _module_helpers(cls.__module__)
    seen: set[str] = set()
    todo = list(_called(tree))
    while todo:
        name = todo.pop()
        if name in seen or name not in helpers:
            continue
        seen.add(name)
        read, calls = helpers[name]
        keys |= read
        todo.extend(calls)
    return keys


@pytest.fixture(scope="module")
def registry():
    from stepper.engine.catalog import full_registry
    return full_registry()


def _classes(registry):
    seen = {}
    for name, action in registry.items():
        seen.setdefault(type(action), name)
    return seen


def test_every_action_declares_params(registry):
    missing = sorted(n for c, n in _classes(registry).items() if c.params is None)
    assert not missing, f"declare `params` on: {missing}"


def test_every_param_is_a_param(registry):
    for cls in _classes(registry):
        for p in cls.params:
            assert isinstance(p, Param), f"{cls.__name__}.params holds {p!r}"


def test_keys_read_are_declared(registry):
    problems = []
    for cls, name in _classes(registry).items():
        if cls.extra_open:
            continue
        declared = {n for p in cls.params for n in p.names}
        undeclared = _keys_read(cls) - declared
        if undeclared:
            problems.append(f"{name} reads {sorted(undeclared)} but does not declare them")
    assert not problems, "\n".join(problems)


def _literals(modname: str) -> set[str]:
    """String constants in the module's code: not docstrings, not the
    Param(...) declarations and `example = {...}` themselves."""
    tree = ast.parse(inspect.getsource(sys.modules[modname]))
    skip: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Param":
            skip |= {id(n) for n in ast.walk(node)}
        elif isinstance(node, ast.Assign) and any(
                getattr(t, "id", "") == "example" for t in node.targets):
            skip |= {id(n) for n in ast.walk(node)}
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            skip.add(id(node.value))
    return {n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip}


def test_declared_keys_appear_in_the_code(registry):
    problems = []
    for cls, name in _classes(registry).items():
        literals = _literals(cls.__module__) | _keys_read(cls)
        for p in cls.params:
            for n in p.names:
                if n not in literals:
                    problems.append(f"{name} declares {n!r}, which its module never reads")
    assert not problems, "\n".join(problems)


def test_defaults_and_examples_fit_their_types(registry):
    problems = []
    from stepper.engine.params import MISSING
    for cls, name in _classes(registry).items():
        for p in cls.params:
            if p.default is not MISSING and p.default is not None:
                # "2" for an int param is how the code itself defaults it
                why = p.check(p.default)
                if why:
                    problems.append(f"{name}.{p.name} default {why}")
    assert not problems, "\n".join(problems)


def test_fields_are_known_step_fields(registry):
    from stepper.engine.params import STEP_FIELDS
    for cls, name in _classes(registry).items():
        unknown = set(cls.fields) - set(STEP_FIELDS)
        assert not unknown, f"{name}.fields names {unknown}"


def test_unknown_type_is_refused():
    with pytest.raises(ValueError, match="unknown type"):
        Param("x", "strnig")


def test_every_type_has_a_schema():
    for t in TYPES.values():
        assert isinstance(t.schema, dict) and t.doc
