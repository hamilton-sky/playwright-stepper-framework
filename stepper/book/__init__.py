"""
stepper/book — one entry point that explains everything an agent needs to build a flow.

    book()                   → contents: live status, domains, components, chapters
    book("start-here")       → the five rules and the chapter table
    book("block/sd_checkout") or book("sd_checkout")  → one block, generated
    book("domain/db"), book("site/saucedemo"), book("types"), book("conditions")
    book("recipes"), book("recipe/api_check"), book("errors"), book("rules")

Hand-written chapters are markdown under chapters/ and recipe skeletons are
JSON under recipes/ (the unit suite validates every one). Everything about
blocks, params, types and domains is generated from the catalog, so it cannot
drift from the code.
"""

from __future__ import annotations

import json
from pathlib import Path

#: Bumped when a chapter's id or shape changes.
BOOK_VERSION = 1

_HERE = Path(__file__).resolve().parent
_CHAPTERS = _HERE / "chapters"
_RECIPES = _HERE / "recipes"


class UnknownChapter(KeyError):
    def __init__(self, chapter: str, suggestions: list[str]):
        self.chapter = chapter
        self.suggestions = suggestions
        hint = f" — did you mean {', '.join(suggestions)}?" if suggestions else ""
        super().__init__(f"no chapter '{chapter}'{hint} Try book('contents').")

    def __str__(self) -> str:
        return self.args[0]


def recipes() -> dict[str, dict]:
    return {p.stem: json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(_RECIPES.glob("*.json"))}


def chapter_ids(catalog: dict | None = None) -> list[str]:
    from stepper.engine.catalog import build_catalog
    cat = catalog or build_catalog()
    ids = ["contents", "start-here", "rules", "types", "conditions", "recipes", "errors"]
    ids += [f"domain/{d}" for d in cat["domains"] if d != "any"]
    ids += [f"site/{c}" for c in _components(cat, "site")]
    ids += [f"recipe/{r}" for r in recipes()]
    ids += [f"block/{b}" for b in cat["blocks"]]
    return ids


def book(chapter: str | None = None) -> str:
    """The chapter as markdown. Raises UnknownChapter with suggestions."""
    from stepper.engine.catalog import build_catalog, resolve_name
    cat = build_catalog()
    cid = (chapter or "contents").strip().strip("/")

    if cid in ("", "contents", "index", "toc"):
        return _contents(cat)
    if (_CHAPTERS / f"{cid}.md").is_file():
        return (_CHAPTERS / f"{cid}.md").read_text(encoding="utf-8")
    if cid == "types":
        return _types(cat)
    if cid in ("conditions", "when"):
        return _conditions(cat)
    if cid == "recipes":
        return _recipes()

    kind, _, name = cid.partition("/")
    if not name:                                    # a bare name
        kind, name = "", cid
    if kind in ("", "block") and resolve_name(name, cat):
        return _block(cat["blocks"][resolve_name(name, cat)], cat)
    if kind in ("", "domain") and name in cat["domains"]:
        return _domain(cat, name)
    if kind in ("", "site", "component") and name in _components(cat):
        return _component(cat, name)
    if kind in ("", "recipe") and name in recipes():
        return _recipe(name, recipes()[name])

    import difflib
    raise UnknownChapter(cid, difflib.get_close_matches(cid, chapter_ids(cat), n=3, cutoff=0.5))


# ── generated chapters ────────────────────────────────────────────────────────

def _components(cat: dict, kind: str | None = None) -> list[str]:
    return sorted({b["component"] for b in cat["blocks"].values()
                   if kind is None or b["kind"] == kind})


def _contents(cat: dict) -> str:
    blocks = cat["blocks"]
    out = [f"# Stepper book — v{BOOK_VERSION} (catalog v{cat['version']})", "",
           f"{len(blocks)} blocks in {len(cat['domains']) - ('any' in cat['domains'])} domains, "
           f"{len(recipes())} recipes. New here? `book('start-here')`.", "",
           "| domain | blocks | components | note |", "|---|---|---|---|"]
    for d, dom in cat["domains"].items():
        out.append(f"| `{d}` | {len(dom['blocks'])} | {', '.join(dom['components'])} | "
                   f"{dom['note'] or 'session-agnostic: runs in any domain'} |")
    out += ["", "| chapter | what |", "|---|---|",
            "| `start-here` | the five rules, and which chapter to read when |",
            "| `rules` | what a workflow and a step look like |",
            "| `types` | every param type |",
            "| `conditions` | every `when` condition, by domain |",
            "| `recipes` | working skeletons to start from |",
            "| `errors` | every issue code validate_flow returns |",
            "| `domain/<name>` | " + ", ".join(f"`{d}`" for d in cat["domains"] if d != "any") + " |",
            "| `site/<name>` | " + ", ".join(f"`{c}`" for c in _components(cat, "site")) + " |",
            "| `block/<name>` | any block name, e.g. `block/sd_checkout` |",
            "", "Tools: `book`, `find_blocks`, `make_step`, `validate_flow`, `save_flow` — "
            "over MCP (`python -m stepper mcp`), the CLI or `stepper.agent_api`. "
            "`start-here` has the table."]
    return "\n".join(out) + "\n"


def _types(cat: dict) -> str:
    out = ["# Types", "",
           "Every param has one of these types. A string holding `{{name}}` is accepted "
           "for any type: it is filled in at run time.", "",
           "| type | means |", "|---|---|"]
    out += [f"| `{n}` | {t['doc']} |" for n, t in cat["types"].items()]
    out += ["", "## Step fields", "", "| field | means |", "|---|---|"]
    out += [f"| `{n}` | {doc} |" for n, doc in cat["step_fields"].items()]
    return "\n".join(out) + "\n"


def _conditions(cat: dict) -> str:
    out = ["# Conditions", "",
           "A step's `when` decides whether it runs: false skips it (status `skipped`). "
           "It is always an object whose key names a condition. A condition from a "
           "domain is available only when some step of the flow acts on that domain; "
           "the core ones and the combinators work everywhere.", "",
           "```json", json.dumps({"action": "ol_add_to_shelf", "description": "Shelve them",
                                  "when": {"context_key_exists": "collected_items"}}, indent=2),
           "```", "", "| condition | domain | true when |", "|---|---|---|"]
    for name, c in cat["conditions"].items():
        out.append(f"| `{name}` | {c['domain'] or 'any'} | {c['doc']} |")
    out += ["", "An unknown name is an error (`unknown_condition`), never a silent skip: "
            "a guard that is misspelled must not quietly run the step it guards."]
    return "\n".join(out) + "\n"


def _param_rows(block: dict) -> list[str]:
    if not block["params"]:
        return ["Takes no params: leave `extra` out."]
    rows = ["| param | type | required | default | meaning |", "|---|---|---|---|---|"]
    for p in block["params"]:
        req = "yes" if p.get("required") else (f"one of *{p['one_of']}*" if p.get("one_of") else "")
        default = f"`{json.dumps(p['default'])}`" if "default" in p else ""
        doc = p.get("doc", "")
        if p.get("enum"):
            doc += " One of " + ", ".join(f"`{json.dumps(e)}`" for e in p["enum"]) + (
                ", in any case." if p.get("ignore_case") else ".")
        if p.get("rule"):
            doc += (" Should " if p.get("rule_severity") == "warning" else " Must ") + p["rule"] + "."
        if p.get("aliases"):
            doc += " Also spelled " + ", ".join(f"`{a}`" for a in p["aliases"]) + "."
        rows.append(f"| `{p['name']}` | `{p['type']}` | {req} | {default} | {doc} |")
    return rows


def _block(b: dict, cat: dict) -> str:
    where = b["domain"] or "any domain"
    out = [f"# {b['name']}", "", b["summary"], "",
           f"- **domain:** `{where}` · **from:** {b['kind']} `{b['component']}`"
           + (" · read-only (safe inside `parallel`)"
              if b["read_only"] and b["domain"] in ("web", None) else
              " · read-only" if b["read_only"] else ""),
           ]
    if b["aliases"]:
        out.append(f"- **also named:** {', '.join(f'`{a}`' for a in b['aliases'])}")
    if b["fields"]:
        out.append(f"- **step fields:** {', '.join(f'`{f}`' for f in b['fields'])}")
    else:
        out.append("- **step fields:** none — no `element`, no `url`")
    if b["sub_step_keys"]:
        out.append(f"- **runs sub-steps from:** {', '.join(f'extra.{k}' for k in b['sub_step_keys'])}")
    out += ["", "## Params", "", *_param_rows(b)]
    example = _with_domain(b.get("example") or _default_example(b), b["domain"])
    out += ["", "## Example", "", "```json", json.dumps(example, indent=2), "```"]
    if b["doc"] and b["doc"].strip() != b["summary"]:
        out += ["", "## Notes", "", b["doc"]]
    out += ["", f"See also: `domain/{where if b['domain'] else 'any'}`"
            + (f", `site/{b['component']}`" if b["kind"] == "site" else "")]
    return "\n".join(out) + "\n"


def _with_domain(step: dict, domain) -> dict:
    """The step as the flow tools write it: domain right after action."""
    if not domain or "domain" in step:
        return step
    out = {"action": step["action"], "domain": domain}
    out.update({k: v for k, v in step.items() if k != "action"})
    return out


def _default_example(b: dict) -> dict:
    step = {"action": b["name"], "description": b["summary"].rstrip(".")}
    if b["domain"]:
        step["domain"] = b["domain"]
    extra = {p["name"]: p.get("example", p.get("default", f"<{p['type']}>"))
             for p in b["params"] if p.get("required")}
    if extra:
        step["extra"] = extra
    return step


def _domain(cat: dict, name: str) -> str:
    dom = cat["domains"][name]
    out = [f"# Domain: {name}", "", dom["note"] or "Blocks that run in any domain.", "",
           "| block | from | summary |", "|---|---|---|"]
    for bn in dom["blocks"]:
        b = cat["blocks"][bn]
        out.append(f"| `{bn}` | {b['component']} | {b['summary']} |")
    return "\n".join(out) + "\n"


def _component(cat: dict, name: str) -> str:
    blocks = [b for b in cat["blocks"].values() if b["component"] == name]
    kind = blocks[0]["kind"]
    out = [f"# {kind.title()}: {name}", ""]
    if kind == "site":
        out += ["Site blocks wrap the site's POMs. They take no `element` and no selector: "
                "the POM's Locators own those.", ""]
    for b in blocks:
        out += [f"## {b['name']}", "", b["summary"], "", *_param_rows(b), ""]
    return "\n".join(out)


def _recipes() -> str:
    out = ["# Recipes", "", "Skeleton flows that validate as they stand. Start from one with "
           "`book('recipe/<name>')`, change the values, `validate_flow`, `save_flow`.", "",
           "| recipe | use when |", "|---|---|"]
    out += [f"| `{n}` | {r.get('use_when', r.get('description', ''))} |" for n, r in recipes().items()]
    return "\n".join(out) + "\n"


def _recipe(name: str, r: dict) -> str:
    flow = {k: v for k, v in r.items() if k != "use_when"}
    return "\n".join([f"# Recipe: {name}", "", r.get("use_when", ""), "", "```json",
                      json.dumps(flow, indent=2), "```", ""])
