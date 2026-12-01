"""
engine/catalog.py — every block a workflow can use, generated from the registry.

A *block* is one registered action: its name, which domain's session it acts
on, which component (engine, a domain folder, a site folder) it comes from,
what it does, and the typed params it reads from `extra` (engine/params.py).

Everything an agent or a person reads about the actions is generated from this
one structure: `stepper schema`, the planner's prompt, the book's block and
domain chapters, the MCP server's `find_blocks`. None of it is written by hand,
so none of it can drift from the code — which is how the planner came to teach
13 of 78 actions.

Building the catalog imports every site's glue module but launches nothing:
glue imports its POMs and Playwright lazily, inside `_execute`.
"""

from __future__ import annotations

import inspect
from functools import lru_cache
from pathlib import Path

from stepper.engine.params import STEP_FIELDS, TYPES, params_of

#: Bumped when the shape of a catalog entry changes, so a consumer that cached
#: one can tell. The book shows it on its contents page.
CATALOG_VERSION = 1

_STEPPER_ROOT = Path(__file__).resolve().parent.parent

#: Short notes on each domain, for the book's domain chapters and find_blocks.
DOMAIN_NOTES: dict[str, str] = {
    "web":  "A browser page, or an Electron app over CDP. Engine actions take an "
            "element cfg; site actions (ol_, sd_, pt_, ti_, pathly_) wrap POMs and never do.",
    "db":   "A SQLite connection, stdlib only. Values are bound, never interpolated.",
    "http": "An app's HTTP API, stdlib only. STEPPER_HTTP_BASE_URL names the app.",
    "mac":  "The logged-in user's Mac: AppleScript, real mouse events, Accessibility.",
    "noop": "No session at all. Keeps the engine honest; useful for trying the runner.",
}


def full_registry(stepper_root: Path | None = None):
    """Engine actions, run_workflow, and every domain's and site's actions."""
    from stepper.bootstrap.infra import register_all_sites
    from stepper.engine.actions.factory import build_default_registry
    from stepper.engine.actions.strategies import RunWorkflowAction

    # run_workflow is bound at pipeline-build time but is a real action name.
    registry = build_default_registry().register(RunWorkflowAction())
    register_all_sites(registry, stepper_root or _STEPPER_ROOT, screenshots_dir=None)
    return registry


def _components(stepper_root: Path) -> dict[str, tuple[str, str]]:
    """Action name -> (kind, component), kind being engine, domain or site."""
    from stepper.bootstrap import discovery
    from stepper.engine.actions.factory import build_default_registry
    from stepper.engine.actions.strategies import RunWorkflowAction

    engine = set(build_default_registry().register(RunWorkflowAction()).names())
    owner = {n: ("engine", "engine") for n in engine}
    for comp in discovery.registered_components(stepper_root):
        reg = build_default_registry()
        discovery.import_register(comp).register(reg, screenshots_dir=None)
        kind = "domain" if comp.root == "domains" else "site"
        for n in set(reg.names()) - engine:
            owner[n] = (kind, comp.name)
    return owner


def _doc(cls) -> tuple[str, str]:
    doc = inspect.getdoc(cls) or ""
    # A class that inherits its docstring has not described itself.
    if cls.__doc__ is None:
        doc = ""
    lines = [ln for ln in doc.splitlines()]
    summary = next((ln.strip() for ln in lines if ln.strip()), "")
    return summary, doc


def block_of(action, name: str, kind: str, component: str, aliases=()) -> dict:
    cls = type(action)
    summary, doc = _doc(cls)
    params = params_of(action) or ()
    block = {
        "name": name,
        "aliases": list(aliases),
        "kind": kind,
        "component": component,
        "domain": getattr(action, "domain", None),
        "summary": summary or name,
        "doc": doc,
        "read_only": bool(getattr(action, "read_only", False)),
        "fields": list(getattr(action, "fields", ()) or ()),
        "params": [p.to_dict() for p in params],
        "sub_step_keys": list(getattr(action, "sub_step_keys", ()) or ()),
        "extra_open": bool(getattr(action, "extra_open", False)),
    }
    example = getattr(action, "example", None)
    if example:
        block["example"] = example
    return block


@lru_cache(maxsize=4)
def _build(root: str) -> dict:
    stepper_root = Path(root)
    registry = full_registry(stepper_root)
    owner = _components(stepper_root)

    by_instance: dict[int, list[str]] = {}
    for name, action in registry.items():
        by_instance.setdefault(id(action), []).append(name)

    blocks: dict[str, dict] = {}
    for name, action in registry.items():
        names = by_instance[id(action)]
        canonical = getattr(action, "action_name", name)
        if name != canonical:
            continue                    # an alias; listed under its action
        kind, component = owner.get(name, ("engine", "engine"))
        blocks[name] = block_of(action, name, kind, component,
                                aliases=[n for n in names if n != canonical])

    domains: dict[str, dict] = {}
    for b in blocks.values():
        d = b["domain"] or "any"
        entry = domains.setdefault(d, {"name": d, "note": DOMAIN_NOTES.get(d, ""),
                                       "components": [], "blocks": []})
        entry["blocks"].append(b["name"])
        if b["component"] not in entry["components"]:
            entry["components"].append(b["component"])
    for entry in domains.values():
        entry["blocks"].sort()
        entry["components"].sort()

    return {
        "version": CATALOG_VERSION,
        "blocks": dict(sorted(blocks.items())),
        "domains": dict(sorted(domains.items())),
        "types": {t.name: {"doc": t.doc, "schema": t.schema} for t in TYPES.values()},
        "step_fields": dict(STEP_FIELDS),
        "conditions": _conditions(),
    }


def _conditions() -> dict[str, dict]:
    """Every `when` condition: the core ones and each registered domain's."""
    from stepper.engine.domain import domain_names, get_domain
    from stepper.engine.runner.when_eval import COMBINATORS, core_conditions

    merged = core_conditions().describe()
    for name in domain_names():
        for cname, info in get_domain(name).conditions().describe().items():
            merged.setdefault(cname, info)
    merged.update({
        "not": {"domain": None, "doc": "True when the condition inside is false: "
                                       "{\"not\": {\"context_key_exists\": \"error\"}}."},
        "all": {"domain": None, "doc": "True when every condition in the list is: "
                                       "{\"all\": [ {...}, {...} ]}."},
        "any": {"domain": None, "doc": "True when at least one condition in the list is: "
                                       "{\"any\": [ {...}, {...} ]}."},
    })
    assert set(COMBINATORS) <= set(merged)
    return merged


def build_catalog(stepper_root: Path | None = None) -> dict:
    """The catalog: {version, blocks, domains, types, step_fields}. Cached."""
    return _build(str(stepper_root or _STEPPER_ROOT))


def resolve_name(name: str, catalog: dict | None = None) -> str | None:
    """The canonical block name for `name`, which may be an alias."""
    cat = catalog or build_catalog()
    if name in cat["blocks"]:
        return name
    for b in cat["blocks"].values():
        if name in b["aliases"]:
            return b["name"]
    return None


# ── JSON Schema ───────────────────────────────────────────────────────────────

def _step_schema(block: dict, catalog: dict) -> dict:
    from stepper.engine.params import Param

    names = [block["name"], *block["aliases"]]
    props: dict = {
        "action": {"enum": names} if len(names) > 1 else {"const": names[0]},
        "description": {"type": "string", "minLength": 1},
        "domain": {"const": block["domain"]} if block["domain"] else {"type": "null"},
        "when": {"type": "object"},
        "retry": {"type": "integer", "minimum": 0},
        "retry_delay_ms": {"type": "integer", "minimum": 0},
        "continue_on_failure": {"type": "boolean"},
        "skip_screenshot": {"type": "boolean"},
        "heal": {"type": "boolean"},
        "heal_assert": {"type": "object"},
    }
    for f in block["fields"]:
        props[f] = {"type": "object"} if f == "element" else {"type": "string"}
    if "input_value" in block["fields"]:
        props["value"] = {"type": "string"}

    extra_props: dict = {}
    required: list[str] = []
    for pd in block["params"]:
        # The rule itself is code and not in the catalog; its words are.
        p = Param(**{("rule_doc" if k == "rule" else k):
                     (tuple(v) if k in ("enum", "aliases") else v)
                     for k, v in pd.items()})
        for n in p.names:
            extra_props[n] = p.json_schema()
        if p.required and not p.aliases:
            required.append(p.name)
    extra: dict = {"type": "object", "properties": extra_props}
    if required:
        extra["required"] = required
    if not block["extra_open"]:
        extra["additionalProperties"] = False
    props["extra"] = extra

    schema = {
        "type": "object",
        "title": block["name"],
        "description": block["summary"],
        "properties": props,
        "required": ["action", "description"],
        "additionalProperties": False,
    }
    if required and not block["fields"]:
        schema["required"].append("extra")
    return schema


def json_schema(catalog: dict | None = None) -> dict:
    """A JSON Schema (2020-12) for a whole workflow file, one branch per block."""
    cat = catalog or build_catalog()
    steps = [_step_schema(b, cat) for b in cat["blocks"].values()]
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://stepper.local/workflow.schema.json",
        "title": "Stepper workflow",
        "description": f"Generated from the action registry, catalog v{cat['version']}.",
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "description": {"type": "string"},
            "variables": {"type": "object"},
            "data": {"type": "array"},
            "steps": {"type": "array", "items": {"$ref": "#/$defs/step"}, "minItems": 1},
        },
        "required": ["steps"],
        "$defs": {"step": {"oneOf": steps}},
    }


# ── Planner prompt ────────────────────────────────────────────────────────────

def _param_line(pd: dict) -> str:
    bits = [f"{pd['name']}: {pd['type']}"]
    if pd.get("required"):
        bits.append("required")
    if "default" in pd:
        bits.append(f"default {pd['default']!r}")
    if pd.get("enum"):
        bits.append("one of " + "/".join(str(e) for e in pd["enum"]))
    if pd.get("one_of"):
        bits.append(f"one of group {pd['one_of']}")
    if pd.get("aliases"):
        bits.append("also " + ", ".join(pd["aliases"]))
    if pd.get("rule"):
        bits.append(("should " if pd.get("rule_severity") == "warning" else "must ") + pd["rule"])
    return ", ".join(bits)


def prompt_block(catalog: dict | None = None, domains: set[str] | None = None) -> str:
    """
    The action reference for a model, grouped by domain. Replaces the planner's
    hand-written list. `domains` narrows it to the domains a request is about.
    """
    cat = catalog or build_catalog()
    out = [f"AVAILABLE ACTIONS (catalog v{cat['version']}). Put every param under "
           "\"extra\". Site and domain actions never take an element or a selector."]
    for dname, dom in cat["domains"].items():
        if domains and dname not in domains and dname != "any":
            continue
        out.append(f"\n## domain: {dname}" + (f" — {dom['note']}" if dom["note"] else ""))
        for name in dom["blocks"]:
            b = cat["blocks"][name]
            head = f"- {name}: {b['summary']}"
            if b["fields"]:
                head += f" [fields: {', '.join(b['fields'])}]"
            out.append(head)
            for pd in b["params"]:
                out.append(f"    extra.{_param_line(pd)}")
    out.append("\n## when conditions — \"when\" is an object; a domain's conditions "
               "need a step in that domain")
    for name, c in cat["conditions"].items():
        if domains and c["domain"] and c["domain"] not in domains:
            continue
        out.append(f"- {name}" + (f" ({c['domain']})" if c["domain"] else "") + f": {c['doc']}")
    return "\n".join(out)
