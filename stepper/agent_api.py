"""
stepper/agent_api.py — the functions an agent builds a flow with.

    book(chapter)                  read the manual; start with book("start-here")
    find_blocks(query, domain)     which blocks fit what you need
    make_step(action, description, extra, ...)   one well-formed step + its issues
    validate_flow(flow)            every problem in a whole flow
    save_flow(flow, name, ...)     validate, then write it into workflows/

The MCP server (stepper/mcp_server.py) and the CLI (`stepper book`, `stepper
blocks`, `stepper validate --json`) are thin wrappers over these, and the unit
suite calls them directly. Every answer is plain JSON-able data.

Nothing here launches a browser or imports Playwright.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

_STEPPER_ROOT = Path(__file__).resolve().parent

#: A workflow name becomes a file name and is resolved across every component.
_NAME = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


def _catalog():
    from stepper.engine.catalog import build_catalog
    return build_catalog()


def _registry():
    from stepper.engine.catalog import full_registry
    return full_registry()


# ── book ──────────────────────────────────────────────────────────────────────

def book(chapter: str | None = None) -> str:
    """A chapter of the Stepper book, as markdown. Unknown ids get suggestions."""
    from stepper.book import UnknownChapter, book as _book
    try:
        return _book(chapter)
    except UnknownChapter as exc:
        return f"# Not found\n\n{exc}\n"


# ── find_blocks ───────────────────────────────────────────────────────────────

def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if len(w) > 1]


#: Words that say nothing about which block is meant.
_STOP = frozenset("""a an and are as at be by do for from get go has in into is it its
    of on or the then to up use with my me i want need should can step steps flow""".split())


def _query_words(query: str) -> list[str]:
    """The words that pick a block, with "log in" / "sign in" read as one word."""
    words = _words(query)
    joined: list[str] = []
    i = 0
    while i < len(words):
        pair = words[i] + words[i + 1] if i + 1 < len(words) else ""
        if pair in ("login", "logout", "signin", "signout", "setup", "checkout"):
            joined.append(pair)
            i += 2
            continue
        joined.append(words[i])
        i += 1
    return list(dict.fromkeys(w for w in joined if w not in _STOP))


def find_blocks(query: str = "", domain: str | None = None,
                component: str | None = None, limit: int = 15) -> dict:
    """
    Blocks that match `query` (words, any order), narrowed to a domain or a
    component. With no query, every block in the narrowed set.
    """
    cat = _catalog()
    if domain and domain not in cat["domains"]:
        return {"blocks": [], "error": f"no domain '{domain}'",
                "domains": [d for d in cat["domains"]]}
    words = _query_words(query)
    scored = []
    for b in cat["blocks"].values():
        if domain and (b["domain"] or "any") != domain:
            continue
        if component and b["component"] != component:
            continue
        name_words = set(_words(b["name"])) | {w for a in b["aliases"] for w in _words(a)}
        summary = set(_words(b["summary"]))
        rest = set(_words(b["doc"])) | {w for p in b["params"] for w in _words(p["name"])}
        # A word in the name is worth most; then the summary, then the rest.
        # Each further query word the block answers adds a bonus, so a block
        # matching two words outranks one matching a single word twice over.
        score, matched, hits = 0, 0, set()
        for w in words:
            hit = 0
            if w in name_words:
                hit += 5
            elif any(n.startswith(w) or w.startswith(n) for n in name_words if len(n) > 2):
                hit += 3
            if w in summary:
                hit += 3
            elif w in rest:
                hit += 1
            score += hit
            matched += bool(hit)
            if hit:
                hits.add(w)
        if words and not score:
            continue
        score += 4 * max(0, matched - 1)
        # Every word of the name (bar its site prefix) asked for: the block is named.
        own = set(_words(b["name"]))
        if b["kind"] != "engine":
            own.discard(b["name"].split("_")[0])
        if words and own and own <= set(words):
            score += 6
        if b["component"] and b["component"] in words:
            score += 4                          # "sd login" names the site
        scored.append([-score, b["name"], b, hits])
    # A component that answers two or more of the words is likely the app the
    # query is about: "checkout cart login" puts SauceDemo's login ahead of
    # every other site's.
    covered: dict[str, set] = {}
    for _, _, b, hits in scored:
        if b["component"]:
            covered.setdefault(b["component"], set()).update(hits)
    for row in scored:
        if row[2]["component"]:
            row[0] -= 2 * max(0, len(covered[row[2]["component"]]) - 1)
    scored.sort(key=lambda r: (r[0], r[1]))
    return {
        "blocks": [{
            "name": b["name"],
            "domain": b["domain"],
            "component": b["component"],
            "summary": b["summary"],
            "fields": b["fields"],
            "params": [{k: p[k] for k in ("name", "type", "required") if k in p}
                       | ({"one_of": p["one_of"]} if p.get("one_of") else {})
                       | ({"enum": p["enum"]} if p.get("enum") else {})
                       for p in b["params"]],
            "chapter": f"block/{b['name']}",
        } for _, _, b, _ in scored[:max(1, limit)]],
        "total": len(scored),
    }


# ── make_step ─────────────────────────────────────────────────────────────────

def make_step(action: str, description: str, extra: dict | None = None, *,
              element: dict | None = None, url: str | None = None,
              input_value: str | None = None, wait_for: str | None = None,
              when=None, continue_on_failure: bool | None = None,
              retry: int | None = None) -> dict:
    """
    One step, shaped the way the runner reads it, with its domain filled in.
    Returns {"step": {...}, "issues": [...], "ok": bool}; the step is returned
    even with issues, so the caller can see what it built.
    """
    from stepper.engine.catalog import resolve_name
    from stepper.engine.flowcheck import check_steps, flow_conditions

    cat = _catalog()
    canonical = resolve_name(action, cat)
    step: dict = {"action": action}
    if canonical and cat["blocks"][canonical]["domain"]:
        step["domain"] = cat["blocks"][canonical]["domain"]
    step["description"] = description
    for key, value in (("url", url), ("element", element), ("input_value", input_value),
                       ("wait_for", wait_for), ("when", when),
                       ("continue_on_failure", continue_on_failure), ("retry", retry)):
        if value is not None:
            step[key] = value
    if extra:
        step["extra"] = copy.deepcopy(extra)
        if canonical:
            body = step["extra"] if isinstance(step["extra"], dict) else {}
            for key in cat["blocks"][canonical]["sub_step_keys"]:
                _stamp_domains(body.get(key), cat)

    registry = _registry()
    issues = [i.to_dict() for i in check_steps(
        [step], registry, conditions=flow_conditions([step], registry))]
    for i in issues:
        i["path"] = i["path"].replace("steps[0]", "step", 1)
    return {"step": step, "ok": not any(i["severity"] == "error" for i in issues),
            "issues": issues}


# ── validate_flow ─────────────────────────────────────────────────────────────

def _parse(flow):
    if isinstance(flow, str):
        try:
            return json.loads(flow), None
        except json.JSONDecodeError as exc:
            return None, f"not JSON: {exc}"
    return flow, None


def validate_flow(flow) -> dict:
    """
    Every problem in a flow: a workflow object, a list of steps, or either as
    a JSON string. {"ok", "errors", "warnings", "domains"}.
    """
    from stepper.engine.flowcheck import check_flow

    data, bad = _parse(flow)
    if bad:
        return {"ok": False, "errors": [{"path": "", "code": "not_json", "message": bad,
                                         "severity": "error"}], "warnings": [], "domains": []}
    issues = check_flow(data, _registry())
    errors = [i.to_dict() for i in issues if i.severity == "error"]
    warnings = [i.to_dict() for i in issues if i.severity != "error"]
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "domains": _domains(data) if not errors else []}


def _domains(flow) -> list[str]:
    """The domains the flow opens, the first-used one first."""
    from stepper.engine.planner.domains import domains_in_step
    from stepper.engine.utils import dict_to_step_config

    steps = flow.get("steps", []) if isinstance(flow, dict) else flow
    seen: list[str] = []
    registry = _registry()
    for raw in steps:
        if not isinstance(raw, dict) or "action" not in raw:
            continue
        for _a, d in domains_in_step(dict_to_step_config(raw), registry):
            if d and d not in seen:
                seen.append(d)
    return seen


# ── save_flow ─────────────────────────────────────────────────────────────────

def _stamp_domains(steps, cat) -> None:
    """Write each step's domain, as the decision on per-step domains has it."""
    from stepper.engine.catalog import resolve_name
    for raw in steps if isinstance(steps, list) else []:
        if not isinstance(raw, dict) or not isinstance(raw.get("action"), str):
            continue
        name = resolve_name(raw["action"], cat)
        if not name:
            continue
        block = cat["blocks"][name]
        if block["domain"] and "domain" not in raw:
            ordered = {"action": raw["action"], "domain": block["domain"]}
            ordered.update({k: v for k, v in raw.items() if k != "action"})
            raw.clear()
            raw.update(ordered)
        body = raw.get("extra", raw) if isinstance(raw.get("extra", raw), dict) else {}
        for key in block["sub_step_keys"]:
            _stamp_domains(body.get(key), cat)


def save_flow(flow, name: str, component: str | None = None, *,
              replace: bool = False, stepper_root: Path | None = None) -> dict:
    """
    Validate the flow, write each step's domain, and save it as
    <component>/workflows/<name>.json. The component defaults to the one that
    owns the flow's first site or domain block. Refuses to overwrite an
    existing workflow unless `replace` is true, and refuses a name another
    component already uses — `run <name>` resolves across all of them.
    """
    from stepper.bootstrap import discovery

    root = stepper_root or _STEPPER_ROOT
    data, bad = _parse(flow)
    if bad:
        return {"saved": False, "error": bad}
    if isinstance(data, list):
        data = {"steps": data}
    data = copy.deepcopy(data)

    if not isinstance(name, str) or not _NAME.match(name):
        return {"saved": False,
                "error": "name must be lower_snake_case, 2-64 characters, starting with a letter"}

    result = validate_flow(data)
    if not result["ok"]:
        return {"saved": False, "error": "the flow has errors; fix them and save again",
                "errors": result["errors"], "warnings": result["warnings"]}

    cat = _catalog()
    if component is None:
        component = next(
            (cat["blocks"][s["action"]]["component"] for s in data.get("steps", [])
             if isinstance(s, dict) and s.get("action") in cat["blocks"]
             and cat["blocks"][s["action"]]["kind"] != "engine"), None)
    if component is None:
        return {"saved": False,
                "error": "the flow uses only engine blocks; say which component it belongs to",
                "components": sorted({c.name for c in discovery.components(root)})}
    try:
        folder = discovery.component_dir(root, component)
    except Exception:
        folder = None
    if folder is None or not Path(folder).is_dir():
        return {"saved": False, "error": f"no component '{component}'",
                "components": sorted({c.name for c in discovery.components(root)})}

    target = Path(folder) / "workflows" / f"{name}.json"
    others = [p for p in discovery.workflow_files(root, name) if p.resolve() != target.resolve()]
    if others:
        return {"saved": False,
                "error": f"another workflow is already named '{name}': {others[0]}"}
    if target.exists() and not replace:
        return {"saved": False, "error": f"{target} exists; pass replace=true to overwrite it",
                "path": str(target)}

    data.pop("domain", None)                    # the deprecated top-level key
    data.setdefault("name", name)
    _stamp_domains(data.get("steps"), cat)
    ordered = {k: data[k] for k in ("name", "description", "variables", "settings",
                                    "continue_on_failure") if k in data}
    ordered.update({k: v for k, v in data.items() if k not in ordered and k != "steps"})
    ordered["steps"] = data["steps"]

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(ordered, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"saved": True, "path": str(target), "component": component,
            "domains": result["domains"], "warnings": result["warnings"],
            "run": f"python stepper/main.py run {name}"}
