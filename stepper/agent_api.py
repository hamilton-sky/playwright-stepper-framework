"""
stepper/agent_api.py — the functions an agent builds a flow with.

    book(chapter)                  read the manual; start with book("start-here")
    find_blocks(query, domain)     which blocks fit what you need
    make_step(action, description, extra, ...)   one well-formed step + its issues
    validate_flow(flow)            every problem in a whole flow
    change_flow(flow, op, path, step)   insert, replace or remove one step of a draft
    save_flow(flow, name, ...)     validate, then write it into workflows/

    list_flows(site, domain)       every saved flow: valid, ready here, last run
    read_flow(name)                one flow's JSON, issues and recent runs
    run_flow(name, variables, ...) run it in its own process; answers its report
    start_run(name, variables, ...) start it the same way and return at once
    find_run(name, tag)            the run folder a started run opened, by its tag
    list_runs(flow, status)        past runs from reports/, newest first
    run_summary(since, flow)       counts and pass rate for the Reports banner
    read_run(run_id)               one run: failures, steps, screenshots, log tail
    screenshot(run_id, name)       one screenshot's file

The MCP server (stepper/mcp_server.py) and the CLI (`stepper book`, `stepper
blocks`, `stepper validate --json`) are thin wrappers over these, and the unit
suite calls them directly. Every answer is plain JSON-able data.

Nothing here launches a browser or imports Playwright: run_flow starts
`stepper run` as a child process, and that process does.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterator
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

def flow_version(raw: bytes) -> str:
    """The version of a flow file: a hash of its bytes, as read_flow reports it."""
    import hashlib
    return hashlib.sha256(raw).hexdigest()[:16]


def _masked_paths(value, path: str = "") -> list[str]:
    """Where a flow holds the mask a secret is shown as, instead of a real value."""
    from stepper.engine.reporter.redact import MASK
    if isinstance(value, dict):
        return [p for k, v in value.items()
                for p in _masked_paths(v, f"{path}.{k}" if path else str(k))]
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in _masked_paths(v, f"{path}[{i}]")]
    return [path] if isinstance(value, str) and MASK in value else []


def _replace_file(target: Path, text: str) -> None:
    """Write `target` whole or not at all: a new file beside it, swapped into its place."""
    import os
    import tempfile
    # A link stays a link: the file it points at is the one that changes.
    target = target.resolve()
    data = text.encode("utf-8")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.stem}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if target.exists():
            mode = target.stat().st_mode & 0o777
        else:
            umask = os.umask(0)
            os.umask(umask)
            mode = 0o666 & ~umask
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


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
              replace: bool = False, expected_version: str | None = None,
              stepper_root: Path | None = None) -> dict:
    """
    Validate the flow, write each step's domain, and save it as
    <component>/workflows/<name>.json. The component defaults to the one that
    owns the flow's first site or domain block. Refuses to overwrite an
    existing workflow unless `replace` is true, and refuses a name another
    component already uses — `run <name>` resolves across all of them.

    `expected_version` is the `version` read_flow gave for the file being
    replaced: when the file has changed since, or is gone, nothing is written
    and the answer's code is "changed". A flow that holds the mask a secret is
    shown as is refused ("masked"), so the mask never replaces the real value.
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

    hidden = _masked_paths(data)
    if hidden:
        return {"saved": False, "code": "masked", "paths": hidden,
                "error": f"{hidden[0]} holds a hidden value, not the real one; type the value"}

    result = validate_flow(data)
    if not result["ok"]:
        return {"saved": False, "code": "invalid", "error": "the flow has errors; fix them and save again",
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

    # A new flow belongs to the user: it goes to their project folder, beside
    # the component it uses (bootstrap/project.py), never into the package.
    from stepper.bootstrap import project
    if project.uses_package_root(root):
        try:
            kind = next(c.root for c in discovery.components(root) if c.name == component)
            target = project.flows_dir(kind, component) / f"{name}.json"
        except project.NoProject as exc:
            return {"saved": False, "error": str(exc)}
    else:
        target = Path(folder) / "workflows" / f"{name}.json"
    others = [p for p in discovery.workflow_files(root, name) if p.resolve() != target.resolve()]
    if others:
        return {"saved": False, "code": "exists",
                "error": f"another workflow is already named '{name}': {others[0]}"}
    if target.exists() and not replace:
        return {"saved": False, "code": "exists", "error": f"{target} exists; pass replace=true to overwrite it",
                "path": str(target)}

    data.pop("domain", None)                    # the deprecated top-level key
    data.setdefault("name", name)
    _stamp_domains(data.get("steps"), cat)
    ordered = {k: data[k] for k in ("name", "description", "variables", "settings",
                                    "continue_on_failure") if k in data}
    ordered.update({k: v for k, v in data.items() if k not in ordered and k != "steps"})
    ordered["steps"] = data["steps"]

    text = json.dumps(ordered, indent=2, ensure_ascii=False) + "\n"
    if expected_version is not None:
        try:
            now = flow_version(target.read_bytes())
        except OSError:
            now = None
        if now != expected_version:
            return {"saved": False, "code": "changed", "path": str(target),
                    "error": f"{target.name} changed on disk since it was read; read it again "
                             "before saving"}
    _replace_file(target, text)
    return {"saved": True, "path": str(target), "component": component,
            "version": flow_version(text.encode("utf-8")),
            "domains": result["domains"], "warnings": result["warnings"],
            "run": f"stepper run {name}  (or run_flow)"}


# ── flows on disk ─────────────────────────────────────────────────────────────
#
# What exists, what one flow holds, and whether this machine can run it. An
# agent that cannot see the shipped flows saves a duplicate of one; an agent
# that cannot read a flow cannot change it.

def _quiet():
    """Keep anything a loader prints off stdout, which the MCP server speaks on."""
    import contextlib
    import sys
    return contextlib.redirect_stdout(sys.stderr)


def _component_of(path: Path, root: Path) -> str:
    from stepper.bootstrap import discovery
    for component in discovery.components(root):
        if path.resolve().is_relative_to(component.path.resolve()):
            return component.name
    return discovery.SHARED


def _is_own(path: Path, root: Path) -> bool:
    """Whether the flow's file sits in a component of the user's project folder."""
    from stepper.bootstrap import discovery
    resolved = path.resolve()
    return any(c.in_project and resolved.is_relative_to(c.path.resolve())
               for c in discovery.components(root))


def _find_flow(name: str, root: Path) -> tuple[Path | None, dict | None]:
    """The one workflow file called `name`, or an error answer naming close ones."""
    import difflib
    from stepper.bootstrap import discovery

    if not isinstance(name, str) or not _NAME.match(name):
        return None, {"error": "name must be a workflow name such as 'sd_happy_path'"}
    matches = discovery.workflow_files(root, name)
    if len(matches) == 1:
        return matches[0], None
    if len(matches) > 1:
        return None, {"error": f"'{name}' names {len(matches)} workflows",
                      "paths": [str(m) for m in matches]}
    known = [p.stem for p in discovery.workflow_files(root)]
    return None, {"error": f"no workflow named '{name}'",
                  "did_you_mean": difflib.get_close_matches(name, known, n=3, cutoff=0.5)}


def _readiness(paths: list[Path]) -> dict[Path, dict]:
    """
    {path: {"ready", "not_ready"}} — what `validate` marks `OK ?`: a valid flow
    whose domain this machine cannot open (no browser, no base URL, ...).
    """
    from stepper.bootstrap import pipeline

    out: dict[Path, dict] = {}
    if not paths:
        return out
    with _quiet():
        try:
            base = pipeline.build_settings(pipeline.RunConfig(workflow_path=str(paths[0])))
        except Exception as exc:                          # noqa: BLE001 — reported, not raised
            return {p: {"ready": None, "not_ready": {"settings": [str(exc)]}} for p in paths}
        for path in paths:
            cfg = pipeline.RunConfig(workflow_path=str(path))
            try:
                report = pipeline.plan_report(
                    cfg, base._replace(storage_state_path=cfg.storage_state_path))
            except Exception:                             # noqa: BLE001 — invalid: validate_flow says why
                out[path] = {"ready": None, "not_ready": {}}
                continue
            out[path] = {"ready": not report.missing, "not_ready": dict(report.missing)}
    return out


def list_flows(site: str | None = None, domain: str | None = None, *,
               check_ready: bool = True, stepper_root: Path | None = None) -> dict:
    """
    Every saved workflow: name, component, title, step count, domains, whether
    it is valid, whether this machine can run it, and its last run. Narrow with
    `site` (a component name or prefix: 'saucedemo', 'sd', 'db') or `domain`.
    """
    from stepper.bootstrap import discovery

    root = stepper_root or _STEPPER_ROOT
    paths = discovery.workflow_files(root)
    if site:
        term = site.lower()
        paths = [p for p in paths if _component_of(p, root).startswith(term)
                 or p.stem.startswith(f"{term}_")]

    last = {}
    for run in _run_dirs(root):
        last.setdefault(_RUN_ID.match(run.name)["label"], run)

    rows = []
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            rows.append({"name": path.stem, "component": _component_of(path, root),
                         "own": _is_own(path, root), "valid": False, "error": f"unreadable: {exc}", "_path": path})
            continue
        steps = data if isinstance(data, list) else data.get("steps", [])
        check = validate_flow(data)
        rows.append({
            "name": path.stem,
            "component": _component_of(path, root),
            "own": _is_own(path, root),
            "title": data.get("name", "") if isinstance(data, dict) else "",
            "steps": len(steps) if isinstance(steps, list) else 0,
            "domains": check["domains"],
            "valid": check["ok"],
            **({"issues": len(check["errors"]) + len(check["warnings"])}
               if check["errors"] or check["warnings"] else {}),
            "last_run": _last_run(last.get(path.stem)),
            "_path": path,
        })
    if domain:
        rows = [r for r in rows if domain in r.get("domains", [])]
    answer: dict = {"flows": rows, "total": len(rows)}
    if check_ready:
        # Each domain's reason once, not once per flow: the same missing
        # browser was repeated on every web flow.
        ready = _readiness([r["_path"] for r in rows if r.get("valid")])
        missing: dict[str, list[str]] = {}
        for r in rows:
            got = ready.get(r["_path"], {"ready": None, "not_ready": {}})
            r["ready"] = got["ready"]
            if got["not_ready"]:
                r["missing"] = sorted(got["not_ready"])
                for d, reasons in got["not_ready"].items():
                    missing.setdefault(d, list(reasons))
        if missing:
            answer["not_ready_here"] = missing
            answer["note"] = ("ready false: the flow is valid, but a domain it uses cannot "
                              "open on this machine as configured (not_ready_here says "
                              "why). run_flow's env can supply what is missing, e.g. "
                              "BROWSER_EXECUTABLE_PATH or a base URL.")
    for r in rows:
        r.pop("_path")
    return answer


def _last_run(run: Path | None) -> dict | None:
    if run is None:
        return None
    row = _run_row(run)
    return {k: row[k] for k in ("run_id", "status", "started_at")}


def read_flow(name: str, *, stepper_root: Path | None = None) -> dict:
    """One saved workflow: its JSON, every issue in it, and its last runs."""
    root = stepper_root or _STEPPER_ROOT
    path, err = _find_flow(name, root)
    if err:
        return err
    try:
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"error": f"unreadable: {exc}", "path": str(path)}
    check = validate_flow(data)
    return {"name": name, "component": _component_of(path, root), "path": str(path),
            "own": _is_own(path, root), "version": flow_version(raw),
            "flow": data, **check,
            "recent_runs": list_runs(flow=name, limit=3, stepper_root=root)["runs"],
            "save_with": f"save_flow(flow, '{name}', replace=true)"}


# ── runs ──────────────────────────────────────────────────────────────────────
#
# A run writes reports/<run_id>/: summary.json, results.json, step_timings.json,
# metadata.json, screenshots/, logs/run.log. These read that folder back, so an
# agent can build a flow, run it, read why it failed, and fix it — all through
# the same tools.

#: <date>_<time>_<label>_<nnn>, as RunReportManager names a run's folder.
_RUN_ID = re.compile(r"^(?P<date>\d{4}-\d{2}-\d{2})_(?P<time>\d{2}-\d{2}-\d{2})_"
                     r"(?P<label>[a-z0-9_.-]+)_(?P<num>\d{3})$")

#: Environment keys run_flow refuses to set: they change what runs, not where.
_ENV_DENIED = re.compile(r"^(PATH|HOME|PYTHON\w*|LD_\w*|DYLD_\w*|VIRTUAL_ENV)$")
_ENV_KEY = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


def _reports(root: Path) -> Path:
    from stepper.bootstrap.project import reports_dir
    return reports_dir(root)


def _report_entries(root: Path) -> Iterator[Path]:
    from stepper.bootstrap.project import NoProject
    try:
        base = _reports(root)
    except NoProject:
        return
    if base.is_dir():
        yield from base.iterdir()


def _run_dirs(root: Path) -> list[Path]:
    """Every run folder, newest first (the names sort by time). None without a project."""
    return sorted((p for p in _report_entries(root) if p.is_dir() and _RUN_ID.match(p.name)),
                  key=lambda p: p.name, reverse=True)


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):     # ValueError: bad JSON or bad UTF-8
        return None


def _report_file(path: Path) -> tuple[dict | None, bool]:
    """A report file's object, and whether the file is there but unusable."""
    data = _load(path)
    if isinstance(data, dict):
        return data, False
    return None, path.exists() or path.is_symlink()


def _number(value) -> bool:
    """A plain, finite number (a comparison with NaN is false)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e15


def _count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _summary(run: Path) -> tuple[dict | None, bool]:
    """summary.json, and whether it is damaged; a damaged one is not used at all."""
    data, damaged = _report_file(run / "summary.json")
    if not data:
        return None, damaged or data is not None
    total, started, took = (data.get(k) for k in ("total_steps", "started_at", "total_duration_ms"))
    sound = (_count(data.get("failed", 0)) and (total is None or _count(total))
             and (started is None or isinstance(started, str)) and (took is None or _number(took)))
    return (data, False) if sound else (None, True)


#: What a recorded step can say. Anything else proves nothing about the step.
_STEP_STATUSES = ("passed", "failed", "skipped", "healed", "warned")

#: What readers rely on in a row's fields; None is fine for each.
_ROW_FIELDS = {
    **dict.fromkeys(("action", "description", "error", "skip_reason"),
                    lambda v: isinstance(v, str)),
    **dict.fromkeys(("confidence", "duration_ms"), _number),
    "screenshots": lambda v: isinstance(v, list),
    "healed_element": lambda v: isinstance(v, dict),
}


def _is_file_name(value) -> bool:
    return (isinstance(value, str) and Path(value).name == value
            and len(value.encode("utf-8", "replace")) <= 255)


def _step_row(raw: dict, position: int) -> tuple[dict, bool]:
    """A recorded row that every reader can use, and whether it was damaged."""
    row = {k: v for k, v in raw.items()
           if v is None or k not in _ROW_FIELDS or _ROW_FIELDS[k](v)}
    damaged = len(row) != len(raw)
    if row.get("status") not in _STEP_STATUSES:
        row["status"], damaged = "unknown", True
    if not _count(row.get("num")):
        row["num"] = position
    if row.get("screenshots"):
        names = [n for n in row["screenshots"] if _is_file_name(n)]
        damaged = damaged or len(names) != len(row["screenshots"])
        row["screenshots"] = names
    return row, damaged


def _run_steps(run: Path) -> tuple[list, bool]:
    """
    The steps of a run, and whether they are damaged: results.json, else the
    lines progress.jsonl has so far.
    """
    results, damaged = _report_file(run / "results.json")
    rows = (results or {}).get("steps")
    if not isinstance(rows, list):
        damaged = damaged or results is not None
        rows = _progress_rows(run)
    steps = []
    for raw in rows:
        if not isinstance(raw, dict):
            damaged = True
            continue
        row, bad = _step_row(raw, len(steps) + 1)
        damaged = damaged or bad
        steps.append(row)
    return steps, damaged


def _progress_rows(run: Path) -> list:
    rows = []
    try:
        text = (run / "progress.jsonl").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return rows
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _planned_steps(run: Path) -> tuple[int, bool]:
    """
    How many steps the run set out to run, and whether flow.json is damaged.
    0 for a run from before runs saved flow.json.
    """
    flow, damaged = _report_file(run / "flow.json")
    if flow is None:
        return 0, damaged
    steps = flow.get("steps")
    return (len(steps), False) if isinstance(steps, list) else (0, True)


def _finished(run: Path) -> tuple[bool, str | None]:
    """Whether finished.json proves the run came to its end, and the problem it names."""
    data, _ = _report_file(run / "finished.json")
    if data is None or not isinstance(data.get("finished_at"), str) or "problem" not in data:
        return False, None
    problem = data["problem"]
    if problem is None or (isinstance(problem, str) and problem):
        return True, problem
    return False, None


def _evidence(run: Path) -> dict:
    """
    What a run's files prove: `summary`, `steps`, `status` and `problem`.

    A failed step settles the status: a run stops there, so fewer rows than planned
    are expected. Without one, anything missing or damaged is a step nobody can vouch
    for, and the run is `incomplete` however green the rest looks. `problem` says why,
    or what else went wrong in a failed run; it is None when there is nothing to say.
    """
    summary, bad_summary = _summary(run)
    steps, bad_steps = _run_steps(run)
    planned, bad_flow = _planned_steps(run)
    ended, problem = _finished(run)
    statuses = [s["status"] for s in steps]
    total = (summary or {}).get("total_steps")
    damaged = [name for name, bad in (("summary.json", bad_summary), ("flow.json", bad_flow),
                                      ("the list of steps", bad_steps)) if bad]
    doubt = None
    if damaged:
        doubt = f"{' and '.join(damaged)} cannot be read or is damaged"
    elif summary is None:
        doubt = "there is no summary: the run stopped early, or is still going"
    elif summary.get("needs_finished") and not ended:
        doubt = ("there is no valid finished.json: the run was cut off while it was ending, "
                 "or is still going")
    # Both counts are needed. The summary's total only covers the steps that were
    # recorded; a flow's sub-workflow adds rows of its own, so more than planned is fine.
    elif total is not None and len(steps) != total:
        doubt = f"{len(steps)} steps are recorded, but the summary counts {total}"
    elif len(steps) < planned:
        doubt = f"only {len(steps)} of the flow's {planned} steps are recorded"

    if summary is not None and (summary.get("failed") or "failed" in statuses):
        status = "failed"
        doubt = doubt if damaged else None
    elif doubt or problem:
        status = "incomplete"
    elif "healed" in statuses:
        status = "healed"
    else:
        status = "passed" if steps else "empty"
    return {"summary": summary, "steps": steps, "status": status, "problem": problem or doubt}


def _run_row(run: Path, evidence: dict | None = None) -> dict:
    m = _RUN_ID.match(run.name)
    evidence = evidence or _evidence(run)
    summary, steps = evidence["summary"] or {}, evidence["steps"]
    shots = run / "screenshots"
    count = lambda s: sum(1 for x in steps if x["status"] == s)      # noqa: E731
    return {
        "run_id": run.name,
        "flow": m["label"],
        "started_at": summary.get("started_at") or f"{m['date']}T{m['time'].replace('-', ':')}",
        "status": evidence["status"],
        "problem": evidence["problem"],
        "total_steps": len(steps), "passed": count("passed"), "failed": count("failed"),
        "healed": count("healed"), "skipped": count("skipped"),
        "duration_ms": summary.get("total_duration_ms"),
        "screenshot_count": sum(1 for _ in shots.glob("*.png")) if shots.is_dir() else 0,
        "thumbnail": _thumbnail(steps, shots),
    }


def _thumbnail(steps: list, shots: Path) -> dict | None:
    """The screenshot a run's card shows: the first failed step's, else the last one taken.

    {"name", "step"}, or None when the run saved none. A failed run is pictured where it
    failed, which is the one picture that explains it."""
    def exists(name):
        return isinstance(name, str) and (shots / name).is_file()

    for step in steps:
        if step.get("status") == "failed":
            names = [n for n in step.get("screenshots") or [] if exists(n)]
            if names:
                return {"name": names[-1], "step": step.get("num")}
    for step in reversed(steps):
        names = [n for n in step.get("screenshots") or [] if exists(n)]
        if names:
            return {"name": names[-1], "step": step.get("num")}
    if shots.is_dir():
        pngs = sorted(shots.glob("*.png"))
        if pngs:
            return {"name": pngs[-1].name, "step": None}
    return None


def _run_date(run: Path) -> str:
    """The run's start date, YYYY-MM-DD, read off its folder name."""
    return _RUN_ID.match(run.name)["date"]


def list_runs(flow: str | None = None, status: str | None = None, limit: int = 20, *,
              offset: int = 0, since: str | None = None,
              stepper_root: Path | None = None) -> dict:
    """
    Past runs, newest first: run_id, flow, start time, status (passed, failed,
    healed, incomplete), `problem` (why it is incomplete), step counts, duration,
    screenshot count and `thumbnail`, the screenshot that pictures the run. Narrow with `flow` (a workflow name),
    `status`, or `since` (a date, YYYY-MM-DD: runs started that day or later).
    `offset` skips that many matches, for paging; `total` counts every match.
    """
    from stepper.bootstrap.project import NoProject
    root = stepper_root or _STEPPER_ROOT
    try:
        reports = _reports(root)
    except NoProject as exc:
        return {"runs": [], "total": 0, "error": str(exc)}
    limit = max(1, min(int(limit or 20), 200))
    offset = max(0, int(offset or 0))
    if since is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(since)):
        return {"runs": [], "total": 0, "error": "since must be a date such as '2026-12-08'"}
    rows, total = [], 0
    for run in _run_dirs(root):
        if since and _run_date(run) < since:
            break                       # newest first: every later folder is older still
        if flow and _RUN_ID.match(run.name)["label"] != flow:
            continue
        if status:
            row = _run_row(run)
            if row["status"] != status:
                continue
        else:
            row = None
        total += 1
        if offset < total <= offset + limit:
            rows.append(row or _run_row(run))
    return {"runs": rows, "total": total, "offset": offset, "reports_dir": str(reports)}


def run_summary(since: str, flow: str | None = None, *, cap: int = 500,
                stepper_root: Path | None = None) -> dict:
    """
    What the Reports banner says about runs started on or after `since` (YYYY-MM-DD):
    how many, how many passed / healed / failed / incomplete, the pass rate over
    finished runs ((passed + healed) / (passed + healed + failed)), the flows whose
    newest run failed, and the newest run. Reads at most `cap` runs (`capped` says so).
    """
    got = list_runs(flow=flow, since=since, limit=1, stepper_root=stepper_root)
    if "error" in got:
        return {"error": got["error"]}
    root = stepper_root or _STEPPER_ROOT
    counts = {"passed": 0, "healed": 0, "failed": 0, "incomplete": 0, "empty": 0}
    latest_by_flow: dict[str, str] = {}
    newest, seen, capped = None, 0, False
    for run in _run_dirs(root):
        if _run_date(run) < since:
            break
        if flow and _RUN_ID.match(run.name)["label"] != flow:
            continue
        if seen >= cap:
            capped = True
            break
        row = _run_row(run)
        seen += 1
        newest = newest or row
        counts[row["status"] if row["status"] in counts else "incomplete"] += 1
        latest_by_flow.setdefault(row["flow"], row["status"])
    finished = counts["passed"] + counts["healed"] + counts["failed"]
    return {
        "since": since, "runs": seen, **counts, "finished": finished,
        "pass_rate": round((counts["passed"] + counts["healed"]) / finished, 4) if finished else None,
        "failing_now": sorted(f for f, st in latest_by_flow.items() if st == "failed"),
        "last_run": newest, "capped": capped,
    }


def _run_dir(run_id: str, root: Path) -> tuple[Path | None, dict | None]:
    from stepper.bootstrap.project import NoProject
    if not isinstance(run_id, str) or not _RUN_ID.match(run_id):
        return None, {"error": "run_id must be a run folder name such as "
                               "'2026-12-14_15-28-03_sd_happy_path_001' (list_runs gives them)"}
    try:
        path = _reports(root) / run_id
    except NoProject as exc:
        return None, {"error": str(exc)}
    if not path.is_dir():
        return None, {"error": f"no run '{run_id}'"}
    return path, None


def _tail(path: Path, lines: int) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return text.splitlines()[-lines:] if lines else []


def read_run(run_id: str | None = None, log_lines: int = 40, *, request_id: str | None = None,
             stepper_root: Path | None = None) -> dict:
    """
    One run's report: summary, every step (status, error, output, screenshots,
    healed_element), the failed steps first in `failures`, the screenshots with
    their paths, the end of run.log, heal suggestions when the healer wrote any,
    and `flow_snapshot`, the flow as it ran (None for older runs).

    `request_id`, instead of `run_id`, finds the run that run_flow started for that
    request, and adds `running`: whether it is still going.
    """
    root = stepper_root or _STEPPER_ROOT
    if request_id is not None:
        if run_id is not None:
            return {"error": "give run_id or request_id, not both"}
        return _read_request(request_id, log_lines, root)
    run, err = _run_dir(run_id, root)
    if err:
        return err
    evidence = _evidence(run)
    steps = evidence["steps"]
    shots_dir = run / "screenshots"

    screenshots, named = [], set()
    for step in steps:
        for name in step.get("screenshots") or []:
            named.add(name)
            screenshots.append({"name": name, "step": step.get("num"),
                                "path": str(shots_dir / name),
                                "exists": (shots_dir / name).is_file()})
    if shots_dir.is_dir():
        for png in sorted(shots_dir.glob("*.png")):
            if png.name not in named:
                screenshots.append({"name": png.name, "step": None,
                                    "path": str(png), "exists": True})

    failures = [_compact_step(s) for s in steps if s.get("status") == "failed"]
    log = run / "logs" / "run.log"
    heal = _load(run / "heal_suggestions.json")
    meta = _report_file(run / "metadata.json")[0] or {}
    flow = _load(run / "flow.json")
    return {
        **_run_row(run, evidence),
        # The flow as this run ran it (variables filled in, includes expanded,
        # secrets masked); None for a run from before runs saved it.
        "flow_snapshot": flow if isinstance(flow, dict) and isinstance(flow.get("steps"), list)
        else None,
        "failures": failures,
        "steps": [_compact_step(s) for s in steps],
        "screenshots": [{"name": x["name"], "step": x["step"]} for x in screenshots
                        if x["exists"]],
        "log_tail": _tail(log, max(0, min(int(log_lines), 500))),
        **({"heal_suggestions": heal} if heal else {}),
        "browser": {k: meta[k] for k in ("browser", "headless") if k in meta},
        "run_options": meta.get("run_options") if isinstance(meta.get("run_options"), dict)
                       else None,
        "report_dir": str(run),
        "next": ("view_screenshot(run_id, name) shows a screenshot; read_flow(flow) "
                 "then save_flow(..., replace=true) fixes the flow"
                 if failures else None),
    }


def _compact_step(step: dict) -> dict:
    """A step row without the fields that say nothing: empty errors, zero confidence."""
    keep = {k: v for k, v in step.items() if v not in ("", None, [], {})}
    if not keep.get("confidence"):
        keep.pop("confidence", None)
    return keep


def screenshot(run_id: str, name: str, *, stepper_root: Path | None = None) -> dict:
    """The file of one screenshot a run saved: {"path", "bytes"} or an error."""
    root = stepper_root or _STEPPER_ROOT
    run, err = _run_dir(run_id, root)
    if err:
        return err
    if not isinstance(name, str) or Path(name).name != name or not name.endswith(".png"):
        return {"error": "name must be a screenshot file name such as 'cart.png' "
                         "(read_run lists them)"}
    path = run / "screenshots" / name
    if not path.is_file():
        found = sorted(p.name for p in (run / "screenshots").glob("*.png"))
        return {"error": f"run '{run_id}' has no screenshot '{name}'", "screenshots": found}
    return {"path": str(path), "bytes": path.stat().st_size}


# ── deletes ───────────────────────────────────────────────────────────────────
#
# What the UI and `stepper delete` call. A refusal is an answer, never a raise:
# {"deleted": False, "error", "code"}, where code is invalid, not_found, running,
# shipped or in_use. Nothing outside the project's reports/ and flows is reachable.

def _refused(code: str, error: str, **more) -> dict:
    return {"deleted": False, "error": error, "code": code, **more}


def _shown(value) -> str:
    return repr(value)[:80]


def _delete_run_dir(run_id, root: Path) -> tuple[Path | None, dict | None]:
    """The run folder to delete from, or the refusal. Checks the id, the symlinks and the lock."""
    from stepper.bootstrap.project import NoProject
    from stepper.engine.reporter import run_lock

    if not isinstance(run_id, str) or not _RUN_ID.fullmatch(run_id):
        return None, _refused("invalid", f"{_shown(run_id)} is not a run folder name such as "
                                         "'2026-12-14_15-28-03_sd_happy_path_001' "
                                         "(list_runs gives them)")
    try:
        reports = _reports(root)
    except NoProject as exc:
        return None, _refused("not_found", str(exc))
    run = reports / run_id
    if reports.is_symlink() or run.is_symlink():
        return None, _refused("invalid", f"run '{run_id}' is reached through a symbolic link; "
                                         "nothing was deleted")
    if not run.is_dir():
        return None, _refused("not_found", f"no run '{run_id}'")
    if run.resolve().parent != reports.resolve():
        return None, _refused("invalid", f"run '{run_id}' is not directly inside the reports "
                                         "folder; nothing was deleted")
    if run_lock.is_held(run / "run.lock"):
        return None, _refused("running", f"run '{run_id}' is still running")
    return run, None


def delete_run(run_id, *, stepper_root: Path | None = None, dry_run: bool = False) -> dict:
    """Delete one run's whole folder: {"deleted": True, "run_id"} or a refusal.

    `dry_run` makes every check and deletes nothing: {"deleted": False, "dry_run": True}."""
    import shutil
    run, err = _delete_run_dir(run_id, stepper_root or _STEPPER_ROOT)
    if err:
        return err
    if dry_run:
        return {"deleted": False, "dry_run": True, "run_id": run_id}
    launch = _load_launch(run / "launch.json", follow_symlinks=False, limit=_LAUNCH_METADATA_LIMIT)
    try:
        if isinstance(launch, dict) and isinstance(launch.get("tag"), str):
            from stepper import run_requests
            run_requests.remember_run(run.parent, launch["tag"], run_id)
        shutil.rmtree(run)
    except OSError as exc:
        return _refused("invalid", f"run '{run_id}' could not be fully deleted: {exc}")
    return {"deleted": True, "run_id": run_id}


def delete_screenshot(run_id, name, *, stepper_root: Path | None = None,
                      dry_run: bool = False) -> dict:
    """Delete one screenshot file of a run: {"deleted": True, "run_id", "name"} or a refusal.

    `dry_run` makes every check and deletes nothing: {"deleted": False, "dry_run": True}."""
    run, err = _delete_run_dir(run_id, stepper_root or _STEPPER_ROOT)
    if err:
        return err
    if (not isinstance(name, str) or not name.endswith(".png") or "/" in name or "\\" in name
            or "\0" in name or Path(name).name != name):
        return _refused("invalid", f"{_shown(name)} is not a screenshot file name such as "
                                   "'cart.png' (read_run lists them)")
    shots = run / "screenshots"
    path = shots / name
    if shots.is_symlink() or path.is_symlink():
        return _refused("invalid", f"screenshot '{name}' is reached through a symbolic link; "
                                   "nothing was deleted")
    if not path.is_file():
        return _refused("not_found", f"run '{run_id}' has no screenshot '{name}'")
    if path.resolve().parent != shots.resolve():
        return _refused("invalid", f"screenshot '{name}' is not inside the run's screenshots "
                                   "folder; nothing was deleted")
    if dry_run:
        return {"deleted": False, "dry_run": True, "run_id": run_id, "name": name}
    try:
        path.unlink()
    except OSError as exc:
        return _refused("invalid", f"screenshot '{name}' could not be deleted: {exc}")
    return {"deleted": True, "run_id": run_id, "name": name}


def delete_flow(name, *, stepper_root: Path | None = None, dry_run: bool = False) -> dict:
    """
    Delete a flow the user saved in the project folder. Refuses one that ships
    with Stepper, a symlink, and a flow a schedule runs. `dry_run` makes every
    check and deletes nothing: {"deleted": False, "dry_run": True}.
    """
    from stepper.bootstrap import project
    from stepper.schedules import store

    root = stepper_root or _STEPPER_ROOT
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        return _refused("invalid", f"{_shown(name)} is not a workflow name such as "
                                   "'sd_happy_path'")
    path, err = _find_flow(name, root)
    if err:
        return _refused("invalid" if "paths" in err else "not_found", err["error"],
                        **{k: v for k, v in err.items() if k != "error"})
    shipped = _refused("shipped", f"'{name}' ships with Stepper; only flows in your project "
                                  "folder can be deleted")
    home = project.find_project()
    if path.is_symlink() or home is None or not _is_own(path, root) \
            or not path.resolve().is_relative_to(home.resolve()):
        if path.is_symlink():
            shipped["error"] = (f"'{name}' is a symbolic link; only a plain file in your "
                                "project folder can be deleted")
        return shipped
    try:
        entries = store.load(home)
    except store.ScheduleFileError as exc:
        return _refused("in_use", f"'{name}' was not deleted: schedules.json cannot be read, "
                                  f"so it cannot be checked whether a schedule uses it ({exc})",
                        schedules=[])
    using = [e for e in entries if name in e.get("flows", [])]
    if using:
        who = ", ".join(e["id"] + (f" ({e['label']})" if e.get("label") else "") for e in using)
        return _refused("in_use", f"'{name}' is used by schedule {who}; remove it from the "
                                  "schedule first", schedules=[e["id"] for e in using])
    if dry_run:
        return {"deleted": False, "dry_run": True, "name": name}
    try:
        path.unlink()
    except OSError as exc:
        return _refused("invalid", f"'{name}' could not be deleted: {exc}")
    try:        # its run settings go with it; an unreadable settings file is not this call's
        from stepper import run_settings
        run_settings.clear_flow(name, stepper_root=root)
    except run_settings.RunSettingsError:
        pass
    return {"deleted": True, "name": name, "path": str(path)}


def run_flow(name: str, variables: dict | None = None, *, flow=None, heal: int = 0,
             viewport: str | None = None, show: bool = False, heal_cache: bool = True,
             env: dict | None = None, timeout_s: int = 600, video: bool = False,
             slow_mo_ms: int | None = None, screenshots: str = "every",
             allow_domains: list[str] | tuple[str, ...] | None = None,
             bundle: bool = False, request_id: str | None = None, cancel=None,
             stepper_root: Path | None = None) -> dict:
    """
    Run a saved workflow and wait for it; answers with what read_run gives for
    the new run, plus the exit code. The run is a separate process (`stepper
    run`), so a browser crash or a hung page cannot take the caller down, and
    its console output never mixes with the MCP stream.

    `variables` are the flow's {{name}} values; `env` sets environment
    variables the domains read (STEPPER_HTTP_BASE_URL, SAUCEDEMO_BASE_URL, ...).
    A flow whose domain is not ready here is refused before anything opens,
    and the answer says what is missing.

    `flow` runs a flow that is not saved: its JSON is validated, written to a
    temporary `<name>.json` and run from there, and the report is filed under
    `name` like any other run. Nothing is added to workflows/.

    `allow_domains` refuses a flow that opens any other domain, before
    anything starts — how a job server keeps the mac domain (scripts on the
    machine) out of reach. `bundle` zips the report folder to report.zip and
    adds `artifacts`: that zip and every screenshot, by absolute path, for a
    caller that uploads files.

    `request_id`, 8 to 64 letters, digits, '-' or '_' that the caller makes up, makes
    a retry safe: the same id runs the flow once. Sent again, it answers with the
    first run's report and `repeated: true`, or with a refusal naming the run when
    that one is still going, did not finish, or was asked for differently.

    `cancel`, a threading.Event, stops the run once another thread sets it. A run also
    stops by itself when the process that called run_flow is gone.
    """
    root = stepper_root or _STEPPER_ROOT
    options = {"heal": heal, "viewport": viewport, "show": show, "heal_cache": heal_cache,
               "env": env, "timeout_s": timeout_s, "video": video, "slow_mo_ms": slow_mo_ms,
               "screenshots": screenshots}
    if request_id is None:
        report = _run_flow_now(name, variables, flow, root, allow_domains, options, cancel=cancel)
    else:
        report = _run_flow_once(request_id, name, variables, flow, root, allow_domains, options,
                                cancel)
    if bundle and report.get("ran"):
        report["artifacts"] = _bundle(Path(report["report_dir"]))
    return report


def run_approved(approved, name: str, *, request_id: str | None = None, cancel=None) -> dict:
    """
    run_flow for protected mode: `approved` is a stepper.protected.Approved, `name` one of
    its flows. The run reads the flow from the approved file itself.
    """
    options = {"heal": 0, "viewport": None, "show": False, "heal_cache": False, "env": None,
               "timeout_s": approved.time_limit_s}
    if request_id is None:
        return _run_flow_now(name, None, None, _STEPPER_ROOT, None, options, cancel=cancel,
                             approved=approved)
    return _run_flow_once(request_id, name, None, None, _STEPPER_ROOT, None, options, cancel,
                          approved=approved)


def _run_flow_now(name: str, variables, flow, root: Path, allow_domains, options: dict,
                  **process) -> dict:
    """Check the flow, run it and answer with its report. `process` goes to _run_flow_process."""
    import shutil
    import tempfile

    if process.get("approved") is not None:
        return _run_flow_process(name, name, root, variables=None, **options, **process)

    scratch = None
    if flow is not None:
        if not isinstance(name, str) or not _NAME.match(name):
            return {"ran": False, "error": "name must be lower_snake_case, 2-64 characters, "
                                           "starting with a letter; the run is filed under it"}
        data, bad = _parse(flow)
        if bad:
            return {"ran": False, "error": bad}
        if isinstance(data, list):
            data = {"steps": data}
        check = validate_flow(data)
        if not check["ok"]:
            return {"ran": False, "error": "the flow has errors; fix them and run again",
                    "errors": check["errors"], "warnings": check["warnings"]}
        domains = check["domains"]
        scratch = Path(tempfile.mkdtemp(prefix="stepper-flow-"))
        path = scratch / f"{name}.json"
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    else:
        path, err = _find_flow(name, root)
        if err:
            return {"ran": False, **err}
        domains = _domains(_load(path) or {}) if allow_domains is not None else []

    try:
        if allow_domains is not None:
            refused = [d for d in domains if d not in allow_domains]
            if refused:
                return {"ran": False,
                        "error": f"this server does not run the {', '.join(refused)} "
                                 f"domain{'s' if len(refused) > 1 else ''}; it allows "
                                 f"{', '.join(allow_domains) or 'none'}",
                        "domains": domains}
        return _run_flow_process(name, str(path) if scratch else name, root,
                                 variables=variables, **options, **process)
    finally:
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)


def _run_flow_once(request_id, name: str, variables, flow, root: Path, allow_domains,
                   options: dict, cancel=None, approved=None) -> dict:
    """run_flow for a request id: run now, or answer with what the id already started."""
    from stepper import run_requests
    from stepper.bootstrap.project import NoProject

    def refused(code: str, error: str, **more) -> dict:
        return {"ran": False, "code": code, "error": error, "request_id": str(request_id)[:64],
                **more}

    if not run_requests.valid_id(request_id):
        return refused("bad_request_id", run_requests.BAD_ID)
    if isinstance(env := options["env"], dict) and "STEPPER_HOME" in env:
        # The run would report into another project, where this id could not find it.
        return refused("bad_request", "env may not set STEPPER_HOME together with a request_id")
    try:
        request = run_requests.Request(_reports(root), request_id)
    except NoProject as exc:
        return refused("no_project", str(exc))

    if flow is not None:
        data, bad = _parse(flow)
        # JSON text, an object and a bare list of steps can all ask for the same flow.
        flow = flow if bad else {"steps": data} if isinstance(data, list) else data
    asked = {"name": name, "flow": flow, "variables": variables or {},
             **options, "viewport": options["viewport"] or None, "env": options["env"] or {}}
    if approved is not None:        # another version of the file is another request
        asked["approved"] = approved.digest
    unsaved = "the request could not be saved, so nothing was started"
    different = ("this request id was used for another flow, or with other variables or "
                 "settings; use a new id")
    try:
        try:
            request.hold()
        except OSError as exc:
            return refused("request_not_saved", f"{unsaved}: {exc}")
        except run_requests.Busy:
            saved = request.load()
            if saved is not None and not request.same(saved, asked):
                return refused("request_differs", different)
            run_id = _requested_run(saved, root) if saved else None
            return refused("request_running",
                           "the run this request started is still going; "
                           "read_run(request_id=...) follows it",
                           **({"run_id": run_id} if run_id else {}))
        saved = request.load()
        run_id = _requested_run(saved, root) if saved else None
        if run_id is not None:
            if not request.same(saved, asked):
                return refused("request_differs", different, run_id=run_id)
            return _repeated(saved, run_id, root, refused)
        if saved is not None and request.may_still_start(saved):
            return refused("request_running", "the run this request started may still be "
                                              "starting; try again in two minutes")
        try:
            tag = request.save_new(name, asked)
        except OSError as exc:
            return refused("request_not_saved", f"{unsaved}: {exc}")
        report = _run_flow_now(name, variables, flow, root, allow_domains, options,
                               tag=tag, popen=request.inherit(), cancel=cancel,
                               approved=approved)
        request.save_end(report)
        return {**report, "request_id": request_id}
    except run_requests.Damaged as exc:
        return refused("request_damaged", "what this request id started cannot be read, so it is "
                                          f"not run again; use a new id ({exc})")
    finally:
        request.release()


def _requested_run(saved: dict, root: Path) -> str | None:
    """The run a saved request started, by its noted id or else by its tag."""
    run_id = saved.get("run_id")
    if isinstance(run_id, str) and _RUN_ID.match(run_id):
        return run_id
    return _find_blocking_run(saved["flow"], saved["tag"], root, set())


def _repeated(saved: dict, run_id: str, root: Path, refused) -> dict:
    """The first run's answer for a request that came again, or why there is none."""
    from stepper.engine.reporter import run_lock

    run, err = _run_dir(run_id, root)
    if err:
        return refused("report_gone", "this request already ran, but its report was deleted; "
                                      "use a new id to run it again", run_id=run_id)
    if run_lock.is_held(run / "run.lock"):
        return refused("request_running", "the run this request started is still going; "
                                          "read_run(request_id=...) follows it", run_id=run_id)
    report = read_run(run_id, stepper_root=root)
    if report["status"] == "incomplete":
        return refused("request_incomplete",
                       f"this request already ran and did not finish: {report['problem']}. Steps "
                       "may already have acted: check, then use a new id to run it again",
                       run_id=run_id)
    # No exit code is known when the server that started the run did not see it end.
    timed_out = saved.get("timed_out") is True
    report.update(ran=True, exit_code=saved.get("exit_code"), timed_out=timed_out,
                  repeated=True, request_id=saved["request_id"])
    if timed_out:
        report["error"] = "stopped at its time limit; the report holds the steps that ran"
    return report


def _read_request(request_id, log_lines: int, root: Path) -> dict:
    """read_run for a request id."""
    from stepper import run_requests
    from stepper.bootstrap.project import NoProject
    from stepper.engine.reporter import run_lock

    if not run_requests.valid_id(request_id):
        return {"error": run_requests.BAD_ID}
    try:
        request = run_requests.Request(_reports(root), request_id)
        saved = request.load()
    except NoProject as exc:
        return {"error": str(exc)}
    except run_requests.Damaged as exc:
        return {"error": f"what request '{request_id}' started cannot be read ({exc})"}
    if saved is None:
        return {"error": f"no request '{request_id}' is saved here: nothing was started for it, "
                         "or it is older than 30 days"}
    starting = request.may_still_start(saved)
    run_id = _requested_run(saved, root)
    about = {"request_id": request_id, "flow": saved["flow"]}
    if run_id is None:
        return {**about, "running": starting, "error":
                "the run has not opened its folder yet; ask again in a moment" if starting else
                "the run stopped before it opened its folder, so no step ran; the same id "
                "can be used again"}
    run, err = _run_dir(run_id, root)
    if err:
        return {**about, "running": False, "run_id": run_id,
                "error": f"this request started run '{run_id}', but its report was deleted"}
    # Asked before the report is read: a run that ends in between reads as running once more,
    # never as an unfinished run that is not running.
    running = run_lock.is_held(run / "run.lock") or request.is_held()
    return {**read_run(run_id, log_lines, stepper_root=root), "request_id": request_id,
            "running": running}


def _bundle(run: Path) -> list[dict]:
    """Zip a run's report folder to report.zip; that zip and each screenshot."""
    import zipfile

    archive = run / "report.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for item in sorted(run.rglob("*")):
            if item.is_file() and item != archive and not item.is_symlink():
                zf.write(item, item.relative_to(run).as_posix())
    files = [archive] + sorted((run / "screenshots").glob("*.png"))
    return [{"path": str(f), "name": f.name,
             "content_type": "application/zip" if f.suffix == ".zip" else "image/png",
             "bytes": f.stat().st_size} for f in files if f.is_file()]


def _run_command(target: str, root: Path, *, variables, heal, viewport, show, heal_cache,
                 env, video=False, slow_mo_ms=None, screenshots="every",
                 ) -> tuple[tuple[list[str], dict, str] | None, dict | None]:
    """
    The argv, environment and working folder of `stepper run <target>`, or a
    refusal answer: what run_flow and start_run share, so both refuse alike.
    """
    import os
    import sys

    cmd = [sys.executable, "-m", "stepper", "run", target]
    if variables:
        if not isinstance(variables, dict):
            return None, {"error": "variables must be an object, e.g. {\"query\": \"Dune\"}"}
        cmd += ["--vars", json.dumps(variables)]
    if heal:
        if not isinstance(heal, int) or not 0 <= heal <= 5:
            return None, {"error": "heal must be a whole number from 0 to 5"}
        cmd += ["--heal", str(heal)]
    if not heal_cache:
        cmd.append("--no-heal-cache")
    if viewport:
        cmd += ["--viewport", str(viewport)]
    if show:
        cmd.append("--show")
    if video:
        cmd.append("--video")
    if slow_mo_ms is not None:
        from stepper.run_settings import check_value
        problem = check_value("slow_mo_ms", slow_mo_ms)
        if problem:
            return None, {"error": problem}
        cmd += ["--slow-mo", str(slow_mo_ms)]
    if screenshots != "every":
        from stepper.run_settings import check_value
        problem = check_value("screenshots", screenshots)
        if problem:
            return None, {"error": problem}
        cmd += ["--screenshots", screenshots]

    from stepper.bootstrap import project
    child_env = dict(os.environ)
    home = project.find_project() if project.uses_package_root(root) else None
    if home is not None:
        child_env[project.ENV_VAR] = str(home)        # the child writes where we read
    if project.is_source_checkout():
        # The child starts in the project folder; a checkout that was never
        # pip-installed is importable only from its own root.
        child_env["PYTHONPATH"] = os.pathsep.join(
            p for p in (str(project.PACKAGE_ROOT.parent), child_env.get("PYTHONPATH")) if p)
    for key, value in (env or {}).items():
        if not _ENV_KEY.match(str(key)) or _ENV_DENIED.match(str(key)):
            return None, {"error": f"env may not set '{key}'"}
        child_env[str(key)] = str(value)
    child_env["PYTHONIOENCODING"] = "utf-8"
    return (cmd, child_env, str(home or root.parent)), None


def _tag_child_run(child_env: dict) -> str:
    import uuid

    tag = uuid.uuid4().hex
    child_env["STEPPER_RUN_TAG"] = tag
    return tag


def start_run(name: str, variables: dict | None = None, *, heal: int = 0,
              viewport: str | None = None, show: bool = False, heal_cache: bool = True,
              env: dict | None = None, video: bool = False, slow_mo_ms: int | None = None,
              screenshots: str = "every", allow_domains: list[str] | tuple[str, ...] | None = None,
              size: str | None = None, size_group: str | None = None,
              stepper_root: Path | None = None) -> dict:
    """
    Start a saved workflow in its own process and return at once, without
    waiting; run_flow is the blocking one. Answers `{"started": True, "flow",
    "tag", "process", "output_path"}`: `process` is the live `subprocess.Popen`
    and `output_path` the file holding the child's stdout and stderr (the
    caller removes it). `find_run(flow, tag)` names the run's folder once the
    child has opened it.

    Keep `process`: the run stops itself when its caller is gone, and letting go of
    `process` looks the same. `run_process.stop(process)` stops the run and everything
    it started; the child leads its own process group for that. A refusal is
    `{"started": False, "error": ...}` with the same causes and words as
    run_flow's: an unknown flow (with `did_you_mean`), a denied env key, bad
    variables, a bad `heal`, a domain `allow_domains` does not list.

    `size` is one named screen size (`phone`, `tablet`, `desktop`) in place of
    `viewport`. Runs started with the same `size_group` count as one set, as
    the sizes of one `run --viewports` do.
    """
    import os
    import tempfile

    from stepper import run_process

    root = stepper_root or _STEPPER_ROOT
    path, err = _find_flow(name, root)
    if err:
        return {"started": False, **err}
    if allow_domains is not None:
        domains = _domains(_load(path) or {})
        refused = [d for d in domains if d not in allow_domains]
        if refused:
            return {"started": False,
                    "error": f"this server does not run the {', '.join(refused)} "
                             f"domain{'s' if len(refused) > 1 else ''}; it allows "
                             f"{', '.join(allow_domains) or 'none'}",
                    "domains": domains}
    parts, err = _run_command(name, root, variables=variables, heal=heal, viewport=viewport,
                              show=show, heal_cache=heal_cache, env=env, video=video,
                              slow_mo_ms=slow_mo_ms, screenshots=screenshots)
    if err:
        return {"started": False, **err}
    cmd, child_env, cwd = parts
    if size:
        from stepper.domains.web.viewport import SIZE_GROUP_VAR
        cmd += ["--viewports", size]
        if size_group:
            child_env[SIZE_GROUP_VAR] = size_group
    tag = _tag_child_run(child_env)
    fd, output_path = tempfile.mkstemp(prefix="stepper-run-", suffix=".log")
    try:
        with os.fdopen(fd, "wb") as out:
            proc = run_process.start(cmd, cwd=cwd, env=child_env, stdout=out)
    except OSError as exc:
        Path(output_path).unlink(missing_ok=True)
        return {"started": False, "error": f"the run could not be started: {exc}"}
    return {"started": True, "flow": name, "tag": tag, "process": proc,
            "output_path": output_path}


# The reporter writes only a 32-character tag. Leave room for JSON formatting.
_LAUNCH_METADATA_LIMIT = 16 * 1024


def _load_launch(path: Path, *, follow_symlinks: bool = True, limit: int | None = None):
    import os
    import stat

    open_flags = getattr(os, "O_NONBLOCK", 0)
    if not follow_symlinks:
        open_flags |= getattr(os, "O_NOFOLLOW", 0)

    def open_metadata(filename, flags):
        return os.open(filename, flags | open_flags)

    try:
        if not stat.S_ISREG(path.stat(follow_symlinks=follow_symlinks).st_mode):
            return None
        # The entry may change between the path check and the open.
        with open(path, "rb", buffering=0, opener=open_metadata) as launch:
            if not stat.S_ISREG(os.fstat(launch.fileno()).st_mode):
                return None
            data = launch.read(-1 if limit is None else limit + 1)
        if limit is None or len(data) <= limit:
            return json.loads(data.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        # Unreadable files, invalid UTF-8 and parser limits make the metadata unusable.
        return None
    return None


def find_run(name: str, tag: str, *, stepper_root: Path | None = None) -> str | None:
    """
    The run_id of the newest run folder labelled `name` whose launch.json holds
    `tag` (the one start_run returned), else None: the child has not opened its
    folder yet, or never did. Only folders named for that flow are read.
    """
    root = stepper_root or _STEPPER_ROOT
    for run in _run_dirs(root):
        if _RUN_ID.match(run.name)["label"] != name:
            continue
        launch = _load_launch(run / "launch.json")
        if isinstance(launch, dict) and launch.get("tag") == tag:
            return run.name
    return None


def _find_blocking_run(name: str, tag: str, root: Path, before: set[str]) -> str | None:
    for run in sorted(_report_entries(root), key=lambda p: p.name, reverse=True):
        match = _RUN_ID.match(run.name)
        if run.name in before or match is None or match["label"] != name:
            continue
        try:
            resolved = run.resolve(strict=True)
            # An archived directory keeps its run ID. An alias cannot claim the report.
            if resolved.name != run.name or not resolved.is_dir():
                continue
        except (OSError, RuntimeError):
            continue
        launch = _load_launch(resolved / "launch.json", follow_symlinks=False,
                              limit=_LAUNCH_METADATA_LIMIT)
        if isinstance(launch, dict) and launch.get("tag") == tag:
            return run.name
    return None


def _run_flow_process(name: str, target: str, root: Path, *, variables, heal, viewport,
                      show, heal_cache, env, timeout_s, video=False, slow_mo_ms=None,
                      screenshots="every", tag=None, popen=None, cancel=None,
                      approved=None) -> dict:
    """
    Start `stepper run <target>` and answer with the report filed under `name`.
    `tag` is the run's tag when the caller saved one; `popen` adds subprocess options;
    `cancel` is run_flow's; `approved` is run_approved's, and then the settings do not count.
    """
    import subprocess  # nosec B404 - for the exception a stopped run raises

    from stepper import run_process

    if approved is not None:
        from stepper import protected
        parts, err = protected.command(approved, name), None
    else:
        parts, err = _run_command(target, root, variables=variables, heal=heal, viewport=viewport,
                                  show=show, heal_cache=heal_cache, env=env, video=video,
                                  slow_mo_ms=slow_mo_ms, screenshots=screenshots)
    if err:
        return {"ran": False, **err}
    cmd, child_env, cwd = parts

    timeout_s = max(5, min(int(timeout_s or 600), 3600))
    if tag is None:
        tag = _tag_child_run(child_env)
    else:
        child_env["STEPPER_RUN_TAG"] = tag
    # An existing ID stays excluded even if its archive becomes accessible after launch.
    before = {p.name for p in _report_entries(root)}
    cancelled = False
    if cancel is not None and cancel.is_set():
        return {"ran": False, "error": "the call was cancelled before the run started"}
    try:
        proc = run_process.run(cmd, cwd=cwd, env=child_env, timeout=timeout_s,
                               cancel=cancel, **(popen or {}))
        code, output, timed_out = proc.returncode, proc.stdout + proc.stderr, False
    except run_process.Cancelled as exc:
        code, output, timed_out, cancelled = None, exc.output, False, True
    except subprocess.TimeoutExpired as exc:
        code, timed_out = None, True
        output = "".join(x.decode("utf-8", "replace") if isinstance(x, bytes) else (x or "")
                         for x in (exc.stdout, exc.stderr))

    run_id = _find_blocking_run(name, tag, root, before)
    tail = output.splitlines()[-30:]
    if run_id is None:
        return {"ran": False, "exit_code": code, "timed_out": timed_out,
                "error": "the run did not start; output_tail says why "
                         "(an unready domain, a bad variable, an invalid flow)",
                "output_tail": tail}
    report = read_run(run_id, stepper_root=root)
    report.update(ran=True, exit_code=code, timed_out=timed_out)
    if timed_out:
        report["error"] = f"stopped after {timeout_s}s; the report holds the steps that ran"
        report["output_tail"] = tail
    if cancelled:
        report["error"] = "the call was cancelled; the report holds the steps that ran"
    return report


# ── schedules ─────────────────────────────────────────────────────────────────
#
# A schedule is a saved list of flows, a time rule and an OS job that runs them
# (stepper/schedules/). These join the store (schedules.json) and the OS job
# backends. A refusal is an `error` in the answer, never a raise; and nothing
# half-made remains: add removes its entry when the job cannot be installed,
# remove keeps its entry when the job cannot be removed.

def _schedule_answer(flag: str, ok: bool, do, root: Path | None = None) -> dict:
    """Run `do(project)`, turning every refusal into {flag: False, "error": ...}.

    The project is the environment's, except for a caller's own `stepper_root`
    (not the real package), which holds its schedules as it holds its reports."""
    from stepper.bootstrap.project import NoProject, uses_package_root
    from stepper.schedules import fire, os_jobs, store
    try:
        return do(fire.project_folder() if uses_package_root(root) else Path(root))
    except (NoProject, store.ScheduleFileError, os_jobs.JobError) as exc:
        return {flag: ok, "error": str(exc)}


def _schedule_row(entry: dict, project) -> dict:
    from datetime import datetime
    from stepper.schedules import fire, store
    when = store.next_run(entry, datetime.now())
    return {**entry, "paused": bool(entry.get("paused")),
            "next_run": when.isoformat(timespec="seconds") if when else None,
            "last": store.read_last(project, entry["id"]),
            "job": fire.job_info(entry, project)}


def _schedule_entry(schedule_id, flows, kind, at, days, every_hours, label, paused) -> dict:
    from stepper.schedules import store
    entry = {"id": schedule_id, "kind": kind}
    if at is not None:
        entry["at"] = at
    if days is not None:
        if isinstance(days, (list, tuple)) and all(d in store.DAYS for d in days):
            days = sorted(set(days), key=store.DAYS.index)
        entry["days"] = days
    if every_hours is not None:
        entry["every_hours"] = every_hours
    entry["flows"] = list(flows) if isinstance(flows, (list, tuple)) else flows
    if label is not None:
        entry["label"] = label
    entry["paused"] = paused
    return entry


def _schedule_refusal(entry: dict, root: Path) -> dict | None:
    """Why `entry` cannot be saved: the store's rule, then each flow resolving."""
    from stepper.schedules import store
    problem = store.validate(entry)
    if problem:
        return {"error": problem}
    for name in entry["flows"]:
        _, err = _find_flow(name, root)
        if err:
            return err
    return None


def _find_schedule(project, schedule_id) -> dict | None:
    from stepper.schedules import store
    return next((e for e in store.load(project) if e["id"] == schedule_id), None)


def list_schedules(*, stepper_root: Path | None = None) -> dict:
    """Every schedule with its next run, last result and OS job."""
    from stepper.schedules import store

    def do(project):
        path = str(store.schedules_path(project))
        return {"schedules": [_schedule_row(e, project) for e in store.load(project)],
                "path": path}
    return _schedule_answer("schedules", [], do, stepper_root)


def add_schedule(flows, kind, *, at=None, days=None, every_hours=None, label=None,
                 stepper_root: Path | None = None) -> dict:
    """Save a schedule, then install its OS job; if that fails the entry is removed again."""
    from stepper.schedules import os_jobs, store
    root = stepper_root or _STEPPER_ROOT

    def do(project):
        entry = _schedule_entry("00000000", flows, kind, at, days, every_hours, label, False)
        refused = _schedule_refusal(entry, root)
        if refused:
            return {"added": False, **refused}
        made = {}

        def append(entries):
            made.update(entry, id=store.new_id(entries))
            return [*entries, dict(made)]
        store.edit(project, append)
        try:
            os_jobs.backend_for().install(made, project)
        except os_jobs.JobError as exc:
            try:
                store.edit(project, lambda es: [e for e in es if e["id"] != made["id"]])
            except store.ScheduleFileError as again:
                return {"added": False, "error": f"{exc}; the entry {made['id']} could not "
                                                 f"be removed again: {again}"}
            return {"added": False, "error": str(exc)}
        return {"added": True, "schedule": _schedule_row(made, project)}
    return _schedule_answer("added", False, do, stepper_root)


def update_schedule(schedule_id, flows, kind, *, at=None, days=None, every_hours=None,
                    label=None, stepper_root: Path | None = None) -> dict:
    """Replace a schedule and its OS job (only when it is not paused). Keeps `paused`."""
    from stepper.schedules import os_jobs, store
    root = stepper_root or _STEPPER_ROOT

    def do(project):
        old = _find_schedule(project, schedule_id)
        if old is None:
            return {"updated": False, "error": f"no schedule '{schedule_id}'"}
        entry = _schedule_entry(schedule_id, flows, kind, at, days, every_hours, label,
                                bool(old.get("paused")))
        refused = _schedule_refusal(entry, root)
        if refused:
            return {"updated": False, **refused}
        store.edit(project, lambda es: [entry if e["id"] == schedule_id else e for e in es])
        if not entry["paused"]:
            try:
                os_jobs.backend_for().install(entry, project)
            except os_jobs.JobError as exc:
                store.edit(project, lambda es: [old if e["id"] == schedule_id else e for e in es])
                return {"updated": False, "error": str(exc)}
        return {"updated": True, "schedule": _schedule_row(entry, project)}
    return _schedule_answer("updated", False, do, stepper_root)


def remove_schedule(schedule_id, *, stepper_root: Path | None = None) -> dict:
    """Remove the OS job, then the entry and its last result; keep the log."""
    from stepper.schedules import os_jobs, store

    def do(project):
        entry = _find_schedule(project, schedule_id)
        if entry is None:
            return {"removed": False, "error": f"no schedule '{schedule_id}'"}
        backend = os_jobs.backend_for()
        if not entry.get("paused"):
            try:
                backend.uninstall(schedule_id, project)
            except os_jobs.JobError as exc:
                return {"removed": False,
                        "error": f"the {backend.name} job for schedule {schedule_id} could "
                                 f"not be removed ({exc}); the schedule is kept, try again"}
        store.edit(project, lambda es: [e for e in es if e["id"] != schedule_id])
        answer = {"removed": True, "id": schedule_id}
        try:
            (store.state_dir(project) / f"{schedule_id}.last.json").unlink(missing_ok=True)
        except OSError as exc:
            answer["warning"] = f"the last result could not be removed: {exc}"
        return answer
    return _schedule_answer("removed", False, do, stepper_root)


def _set_paused(schedule_id, paused: bool, root: Path | None = None) -> dict:
    from stepper.schedules import os_jobs, store

    def do(project):
        entry = _find_schedule(project, schedule_id)
        if entry is None:
            return {"paused": None, "error": f"no schedule '{schedule_id}'"}
        backend = os_jobs.backend_for()
        if paused:
            backend.uninstall(schedule_id, project)
        else:
            backend.install(entry, project)
        changed = {**entry, "paused": paused}
        try:
            store.edit(project, lambda es: [changed if e["id"] == schedule_id else e for e in es])
        except store.ScheduleFileError:
            if paused:
                backend.install(entry, project)
            else:
                backend.uninstall(schedule_id, project)
            raise
        return {"paused": paused, "schedule": _schedule_row(changed, project)}
    return _schedule_answer("paused", None, do, root)


def pause_schedule(schedule_id, *, stepper_root: Path | None = None) -> dict:
    """Remove the OS job and mark the schedule paused; the entry stays."""
    return _set_paused(schedule_id, True, stepper_root)


def resume_schedule(schedule_id, *, stepper_root: Path | None = None) -> dict:
    """Install the OS job again and clear `paused`."""
    return _set_paused(schedule_id, False, stepper_root)


def run_schedule(schedule_id, *, stepper_root: Path | None = None) -> dict:
    """Run a schedule's flows now, in order, and record the last result (even when paused)."""
    from stepper.schedules import fire
    root = stepper_root or _STEPPER_ROOT
    return _schedule_answer("ran", False, lambda project: fire.run(project, schedule_id, root), root)


# ── one change to a flow ──────────────────────────────────────────────────────

#: One hop to a step: the list's key and the index, after `extra.` when it sits there.
_PATH_HOP = re.compile(r"(?:^|\.)(extra\.)?([A-Za-z_]\w*)\[(\d{1,6})\]")


def draft_version(flow) -> str:
    """The version of a flow that is not a file yet: a hash of what it holds."""
    return flow_version(json.dumps(flow, sort_keys=True, ensure_ascii=False,
                                   separators=(",", ":")).encode("utf-8", "surrogatepass"))


def _step_list_at(flow: dict, path) -> tuple[list | None, int]:
    """The list of steps `path` points into and its index: steps[2].extra.steps[0]."""
    from stepper.engine.catalog import resolve_name

    hops = list(_PATH_HOP.finditer(path)) if isinstance(path, str) else []
    if not hops or "".join(h[0] for h in hops) != path or hops[0][1] or hops[0][2] != "steps":
        return None, 0
    cat = _catalog()
    steps, index = flow.get("steps"), int(hops[0][3])
    for hop in hops[1:]:
        if not isinstance(steps, list) or index >= len(steps) or not isinstance(steps[index], dict):
            return None, 0
        step, key = steps[index], hop[2]
        action = step.get("action")
        name = resolve_name(action, cat) if isinstance(action, str) else None
        # Sub-steps sit in `extra`, or beside the action when the step has no extra.
        body = step.get("extra") if hop[1] else None if "extra" in step else step
        if not name or key not in cat["blocks"][name]["sub_step_keys"] or not isinstance(body, dict):
            return None, 0
        steps, index = body.get(key), int(hop[3])
    return (steps, index) if isinstance(steps, list) else (None, 0)


def change_flow(flow, op: str, path: str, step: dict | None = None, *,
                expected_version: str | None = None) -> dict:
    """
    One change to a flow that is not saved: `op` is insert, replace or remove, and
    `path` names the step, in the form validate_flow reports: `steps[3]`, or
    `steps[2].extra.steps[0]` inside a block that runs steps. An insert puts the
    step before the one at `path`; an index one past the end appends.

    Answers {"ok", "flow", "version", "path", "issues", "errors", "warnings"}: the
    changed copy, its draft version, and `issues`, the part of the flow's errors
    and warnings that belongs to the step at `path`. With `expected_version` (the
    draft_version of the flow the change was made for) a flow that has changed
    since is refused, code "changed". Nothing is written.
    """
    data, bad = _parse(flow)
    if bad:
        return {"ok": False, "code": "not_json", "error": bad}
    if isinstance(data, list):
        data = {"steps": data}
    if not isinstance(data, dict):
        return {"ok": False, "code": "not_a_flow", "error": "a workflow is an object with 'steps'"}
    if expected_version is not None and draft_version(data) != expected_version:
        return {"ok": False, "code": "changed",
                "error": "the flow changed since this change was made for it"}
    if op not in ("insert", "replace", "remove"):
        return {"ok": False, "code": "bad_op", "error": "op must be insert, replace or remove"}
    if op != "remove" and not isinstance(step, dict):
        return {"ok": False, "code": "bad_step", "error": f"{op} needs a step"}
    data = copy.deepcopy(data)
    steps, index = _step_list_at(data, path)
    if steps is None or index > len(steps) or (index == len(steps) and op != "insert"):
        return {"ok": False, "code": "bad_path", "error": f"no step at {_shown(path)}"}
    if op == "remove":
        del steps[index]
    else:
        new = copy.deepcopy(step)
        _stamp_domains([new], _catalog())
        steps[index:index if op == "insert" else index + 1] = [new]
    result = validate_flow(data)
    own = [] if op == "remove" else [
        i for i in [*result["errors"], *result["warnings"]]
        if i["path"] == path or i["path"].startswith((f"{path}.", f"{path}["))]
    return {"ok": True, "flow": data, "version": draft_version(data), "path": path,
            "issues": own, "errors": result["errors"], "warnings": result["warnings"]}
