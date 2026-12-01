"""
engine/flowcheck.py — what a step's params, fields and domain must look like.

PlanValidator has always checked that a step names a registered action and
carries a description. It never looked inside `extra`, so a misspelled key
(`zip_code` for `zip`) shipped the action's default, and a selector in a site
action's step broke the three-layer contract without a word. The checks here
read each action's declared `params` and `fields` (engine/params.py) and say
what is wrong in a form both a person and an agent can act on:

    Issue(path="steps[3].extra.zip_code", code="unknown_param",
          message="sd_checkout has no param 'zip_code'",
          fix="use 'zip'", did_you_mean=["zip"])

`step_issues` is the core, shared by PlanValidator (which joins the messages
into its existing error text) and `check_flow`, which reads a raw workflow
dict — the only place that can see a key `dict_to_step_config` would drop.
"""

from __future__ import annotations

import difflib
from dataclasses import asdict, dataclass, field

from stepper.engine.params import MISSING, SELECTOR_KEYS, STEP_FIELDS, find_param

#: Top-level step keys `dict_to_step_config` reads. Anything else at the top of
#: a step that also has an `extra` is dropped on the floor at run time.
TOP_LEVEL = frozenset(STEP_FIELDS) | {"domain"}

#: Workflow-file keys that mean something. Others are reported as warnings.
FLOW_KEYS = frozenset({"name", "description", "variables", "settings", "steps",
                       "continue_on_failure", "domain", "$schema"})


@dataclass
class Issue:
    path: str
    code: str
    message: str
    severity: str = "error"          # error | warning
    fix: str = ""
    did_you_mean: list[str] = field(default_factory=list)
    see: str = ""                    # a book chapter id

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in ("", [], None)}


def _close(name: str, options, n: int = 3) -> list[str]:
    return difflib.get_close_matches(name, list(options), n=n, cutoff=0.6)


def _is_glue(action) -> bool:
    try:
        from stepper.engine.glue.glue_action import GlueAction
    except Exception:
        return False
    return isinstance(action, GlueAction)


def step_issues(action, name: str, *, extra: dict, element: dict | None = None,
                domain=None, path: str = "") -> list[Issue]:
    """
    The param, field and domain problems of one step whose action is known.

    `action` is the registered instance; `name` the name the step used.
    """
    issues: list[Issue] = []
    params = getattr(action, "params", None)
    if params is None:
        return issues                       # undeclared — nothing to check against
    fields = set(getattr(action, "fields", ()) or ())
    see = f"block/{getattr(action, 'action_name', name)}"
    ex_path = f"{path}.extra" if path else "extra"

    # An element cfg only means something to the engine actions that resolve one.
    if element and "element" not in fields:
        why = ("site actions find their elements in POM Locators, never in a flow"
               if _is_glue(action) else f"{name} does not resolve an element")
        issues.append(Issue(f"{path}.element" if path else "element", "element_not_accepted",
                            f"{name} takes no element — {why}",
                            fix="remove 'element'", see=see))

    # The domain field, when given, must be the one the action acts on.
    if domain not in (None, ""):
        own = getattr(action, "domain", None)
        if own is None:
            issues.append(Issue(f"{path}.domain" if path else "domain", "domain_mismatch",
                                f"{name} works in any domain; drop 'domain' or leave it out",
                                severity="warning", fix="remove 'domain'", see=see))
        elif domain != own:
            issues.append(Issue(f"{path}.domain" if path else "domain", "domain_mismatch",
                                f"{name} acts on domain '{own}', not '{domain}'",
                                fix=f"set domain to '{own}'", did_you_mean=[own],
                                see=f"domain/{own}"))

    if not isinstance(extra, dict):
        issues.append(Issue(ex_path, "bad_type", "extra must be an object",
                            fix="make extra a JSON object", see=see))
        return issues

    declared = {n for p in params for n in p.names}
    if not getattr(action, "extra_open", False):
        for key in extra:
            if key in declared:
                continue
            if key in SELECTOR_KEYS and _is_glue(action):
                issues.append(Issue(f"{ex_path}.{key}", "selector_in_flow",
                                    f"{name} is a site action and takes no '{key}' — "
                                    "selectors live in the POM's Locators, never in a flow",
                                    fix=f"remove '{key}'", see="rules"))
                continue
            close = _close(key, declared)
            msg = (f"{name} has no param '{key}'" +
                   (f" — did you mean {', '.join(repr(c) for c in close)}?" if close else
                    (f"; it takes {', '.join(sorted(declared))}" if declared
                     else "; it takes no params")))
            issues.append(Issue(f"{ex_path}.{key}", "unknown_param", msg,
                                fix=f"use '{close[0]}'" if close else f"remove '{key}'",
                                did_you_mean=close, see=see))

    groups: dict[str, list] = {}
    for p in params:
        given = [n for n in p.names if n in extra]
        if p.one_of:
            groups.setdefault(p.one_of, []).append((p, bool(given)))
        if p.required and not given:
            issues.append(Issue(f"{ex_path}.{p.name}", "missing_param",
                                f"{name} needs extra.{p.name} ({p.type})"
                                + (f": {p.doc}" if p.doc else ""),
                                fix=f"add extra.{p.name}", see=see))
        for n in given:
            why = p.check(extra[n])
            if why:
                code = "bad_enum" if p.enum and "one of" in why else "bad_type"
                issues.append(Issue(f"{ex_path}.{n}", code,
                                    f"{name}: extra.{n} {why}",
                                    fix=(f"use one of {', '.join(map(repr, p.enum))}"
                                         if p.enum else f"give a {p.type}"),
                                    did_you_mean=_close(str(extra[n]), map(str, p.enum))
                                    if p.enum else [], see=see))
    for group, members in groups.items():
        if not any(given for _, given in members):
            names = [p.name for p, _ in members]
            issues.append(Issue(ex_path, "missing_one_of",
                                f"{name} needs one of extra.{' / extra.'.join(names)}",
                                fix=f"add one of {', '.join(names)}", see=see))
    return issues


def check_steps(steps, registry, path: str = "steps") -> list[Issue]:
    """Every problem in a list of raw step dicts, sub-steps included."""
    from stepper.engine.planner.domains import body_of

    issues: list[Issue] = []
    known = registry.names()
    if not isinstance(steps, list):
        return [Issue(path, "not_a_list", f"{path} must be a list of steps")]
    for i, raw in enumerate(steps):
        where = f"{path}[{i}]"
        if not isinstance(raw, dict):
            issues.append(Issue(where, "not_a_step",
                                f"{where} is {type(raw).__name__}, not a step"))
            continue
        if "include" in raw and "action" not in raw:
            if not isinstance(raw["include"], str) or not raw["include"]:
                issues.append(Issue(f"{where}.include", "bad_type",
                                    "include must be a workflow path"))
            continue                        # expanded at plan time; checked there
        name = raw.get("action")
        if not isinstance(name, str) or not name:
            issues.append(Issue(f"{where}.action", "missing_action", "step has no 'action'",
                                fix="add an action; find_blocks lists them", see="contents"))
        elif name not in known:
            close = _close(name, known)
            issues.append(Issue(f"{where}.action", "unknown_action",
                                f"unknown action '{name}'" +
                                (f" — did you mean {', '.join(repr(c) for c in close)}?"
                                 if close else ""),
                                fix=f"use '{close[0]}'" if close else "see find_blocks",
                                did_you_mean=close, see="contents"))
            name = None
        if not raw.get("description"):
            issues.append(Issue(f"{where}.description", "missing_description",
                                "step has no 'description'",
                                fix="say in words what the step does", see="rules"))
        if "extra" in raw:
            for key in raw:
                if key not in TOP_LEVEL:
                    close = _close(key, TOP_LEVEL)
                    issues.append(Issue(f"{where}.{key}", "unknown_field",
                                        f"'{key}' is not a step field, and with 'extra' "
                                        "present it is ignored at run time",
                                        fix=f"move it into extra" if not close
                                        else f"use '{close[0]}'",
                                        did_you_mean=close, see="types"))
        if not name:
            continue
        action = registry.create(name)
        extra = body_of(raw)
        if "extra" not in raw:
            extra = {k: v for k, v in raw.items() if k not in TOP_LEVEL}
        issues.extend(step_issues(action, name, extra=extra,
                                  element=raw.get("element") or None,
                                  domain=raw.get("domain"), path=where))
        for key in getattr(action, "sub_step_keys", ()) or ():
            if key in extra:
                prefix = f"{where}.extra.{key}" if "extra" in raw else f"{where}.{key}"
                issues.extend(check_steps(extra[key], registry, prefix))
    return issues


def check_flow(flow, registry=None) -> list[Issue]:
    """
    Every problem in a workflow: a dict with `steps`, or a bare list of steps.
    Never raises; a flow that is not JSON-shaped is one issue.
    """
    if registry is None:
        from stepper.engine.catalog import full_registry
        registry = full_registry()
    if isinstance(flow, list):
        return check_steps(flow, registry)
    if not isinstance(flow, dict):
        return [Issue("", "not_a_flow", "a workflow is an object with 'steps'")]
    issues: list[Issue] = []
    for key in flow:
        if key not in FLOW_KEYS:
            issues.append(Issue(key, "unknown_flow_key", f"'{key}' is not a workflow key",
                                severity="warning", fix=f"remove '{key}'",
                                did_you_mean=_close(key, FLOW_KEYS)))
    if "domain" in flow:
        issues.append(Issue("domain", "deprecated_domain_key",
                            "the top-level 'domain' is no longer read: a run's domains "
                            "come from its steps' actions",
                            severity="warning", fix="remove 'domain'", see="rules"))
    if "steps" not in flow:
        issues.append(Issue("steps", "missing_steps", "a workflow needs 'steps'"))
        return issues
    if isinstance(flow["steps"], list) and not flow["steps"]:
        issues.append(Issue("steps", "no_steps", "'steps' is empty"))
    issues.extend(check_steps(flow["steps"], registry))
    return issues


def errors(issues: list[Issue]) -> list[Issue]:
    return [i for i in issues if i.severity == "error"]


__all__ = ["Issue", "step_issues", "check_steps", "check_flow", "errors", "MISSING"]
