"""
planner/validator.py — Validates AI-generated step plans against the action registry.

Collects ALL errors before raising so callers get a complete picture,
not just the first failure.
"""

from __future__ import annotations

import difflib

from stepper.engine.interfaces import StepConfig
from stepper.engine.planner.domains import body_of, domains_in_step


class PlanValidationError(Exception):
    """Raised when one or more steps in a plan fail validation."""

    def __init__(self, message: str, bad_steps: list[StepConfig]):
        super().__init__(message)
        self.bad_steps = bad_steps


class PlanValidator:
    """
    Validates that every step in a plan references a registered action, carries
    a non-empty description, guards itself with conditions this run's domain
    actually understands, and names only domains the run can open.

    Usage:
        PlanValidator.validate(steps, registry, conditions, domains)
    """

    @staticmethod
    def validate(steps: list[StepConfig], registry,
                 conditions=None, domains=None) -> None:
        """
        Check all steps against the registry.
        Raises PlanValidationError listing every problem found.

        `conditions` is the run's ConditionRegistry. When given, every `when`
        clause is checked against it — a misspelled condition used to fail open
        at runtime and silently run the step it was meant to guard, so catching
        it here is the whole point of passing one.

        `domains` is the names of the domains registered for this run. When
        given, every step's action — and every sub-step's — must declare one of
        them. Without it the mismatch surfaces as UnknownDomainError partway
        through the run, after a browser has already launched (M5).
        """
        known = registry.names()
        errors: list[str] = []
        bad: list[StepConfig] = []
        saw_unknown_action = False
        saw_unknown_condition = False
        saw_unknown_domain = False

        for i, step in enumerate(steps, 1):
            step_errors: list[str] = []

            if not step.action:
                step_errors.append("missing 'action'")
            elif step.action not in known:
                saw_unknown_action = True
                step_errors.append(
                    f"unknown action '{step.action}'"
                    + _did_you_mean(step.action, known)
                )
            else:
                # What the action declares it reads (engine/params.py): unknown
                # and missing params, wrong types, an element or a selector
                # where the action takes none, a domain that is not its own.
                step_errors.extend(_param_errors(
                    registry, step.action, step.extra, step.element, step.domain))

            # Sub-steps are steps, and get the same checks. They live in extra,
            # so the loop above never saw them: a typo inside a for_each_item
            # body passed validate and surfaced only at run time, after a
            # session had opened.
            for problem, unknown in _sub_step_errors(
                    step.action, step.extra, known, registry):
                saw_unknown_action = saw_unknown_action or unknown
                step_errors.append(problem)

            if not step.description:
                step_errors.append("missing 'description'")

            if conditions is not None and step.when is not None \
                    and not isinstance(step.when, dict):
                step_errors.append(
                    f"when must be an object such as {{\"context_key_exists\": \"name\"}}; "
                    f"got {type(step.when).__name__}")
            elif conditions is not None:
                for bad_key in _unknown_conditions(step, conditions):
                    saw_unknown_condition = True
                    step_errors.append(
                        f"unknown when-condition '{bad_key}'"
                        + _did_you_mean(bad_key, conditions.names())
                    )

            if domains is not None:
                for action_name, domain in domains_in_step(step, registry):
                    if domain is None or domain in domains:
                        continue
                    saw_unknown_domain = True
                    step_errors.append(
                        f"action '{action_name}' acts on domain '{domain}', "
                        f"which this run has no session for"
                        + _did_you_mean(domain, sorted(domains))
                    )

            if step_errors:
                label = step.description or step.action or "<empty step>"
                errors.append(f"Step {i} ({label}): " + "; ".join(step_errors))
                bad.append(step)

        if errors:
            message = f"{len(errors)} validation error(s):\n" + "\n".join(errors)
            # The full action list is long; print it once at the end rather than
            # repeating it inside every unknown-action error.
            if saw_unknown_action:
                message += "\n\nRegistered actions:\n  " + "\n  ".join(known)
            if saw_unknown_condition:
                message += ("\n\nRegistered when-conditions:\n  "
                            + "\n  ".join(conditions.names()))
            if saw_unknown_domain:
                message += ("\n\nRegistered domains:\n  "
                            + "\n  ".join(sorted(domains)))
            raise PlanValidationError(message, bad_steps=bad)


def _unknown_conditions(step: StepConfig, conditions) -> list[str]:
    """
    Unrecognised `when` keys on a step and on any sub-steps it carries.

    for_each_item, parallel and paginate hold their sub-steps as raw dicts in
    extra, so those `when` clauses never reach this validator as StepConfigs.
    They are checked here rather than left to fail at runtime, where the old
    fail-open behaviour is still the last resort.
    """
    found: list[str] = []
    if step.when:
        found.extend(conditions.unknown_keys(step.when))
    found.extend(_unknown_conditions_in(step.extra, conditions))
    return found


def _unknown_conditions_in(node, conditions) -> list[str]:
    """Walk raw sub-step dicts looking for `when` clauses."""
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "when":
                found.extend(conditions.unknown_keys(value))
            else:
                found.extend(_unknown_conditions_in(value, conditions))
    elif isinstance(node, list):
        for item in node:
            found.extend(_unknown_conditions_in(item, conditions))
    return found


def _dispatch_keys(action_name, registry) -> tuple[str, ...]:
    """
    The `extra` keys this action dispatches sub-steps from, as it declares
    them. Empty for anything the registry does not know — an unregistered
    action already has an error of its own, and a second one about its body
    would only bury it.
    """
    try:
        action = registry.create(action_name)
    except Exception:
        return ()
    return tuple(getattr(action, "sub_step_keys", ()) or ())


def _sub_step_errors(action_name, extra, known: list[str],
                     registry) -> list[tuple[str, bool]]:
    """
    The same checks a top-level step gets, applied to every sub-step below it,
    plus the shape checks a nested body needs and a top-level list cannot.

    Returns (message, names_an_unknown_action) pairs, in order, duplicates
    kept: the same typo in two places is two things to fix, and the error list
    is what a person reads.

    A nested step is a step, so a missing action, an unregistered one and a
    missing description each have to fail validation the way they do at the top
    level. Extracting only the *names* that were already well-formed strings —
    the first version of this — silently dropped a sub-step with no action at
    all, which the factory then rejects at run time with a session already open.

    Malformed *containers* are reported for the same reason rather than
    skipped. A dispatcher hands each entry straight to `dict_to_step_config`,
    so `{"steps": ["not a step"]}` dies with

        AttributeError: 'str' object has no attribute 'get'

    once the run has started. This is the one place that can say so first.
    Note that `sub_step_dicts` stays lenient: it feeds domain *discovery*,
    where a guess costs nothing and a crash costs the run.

    Which keys hold sub-steps is asked of the action, never guessed from the
    name. `extra` is an open bag of action-specific keys and factory.py
    promises a new action needs "zero other changes", so a validator that
    assumed any `extra.steps` was executable would reject an action using that
    name for its own data. Guessing has already cost once here: `run_workflow`
    passes arbitrary `extra.vars` through, and `{"vars": {"action": "archive"}}`
    read as a sub-step naming an action.
    """
    found: list[tuple[str, bool]] = []
    if not isinstance(extra, dict):
        return found

    for key in _dispatch_keys(action_name, registry):
        if key not in extra:
            continue
        body = extra[key]
        if not isinstance(body, list):
            found.append((
                f"extra.{key} is {type(body).__name__}, not a list of steps", False))
            continue

        for i, raw in enumerate(body, 1):
            where = f"{key}[{i}]"
            if not isinstance(raw, dict):
                found.append((
                    f"{where} is {type(raw).__name__}, not a step", False))
                continue

            action = raw.get("action")
            label  = raw.get("description") or action or where

            if not isinstance(action, str) or not action:
                found.append((f"sub-step '{label}': missing 'action'", False))
            elif action not in known:
                found.append((
                    f"unknown action '{action}' in a sub-step"
                    + _did_you_mean(action, known), True))

            if not raw.get("description"):
                found.append((f"sub-step '{label}': missing 'description'", False))

            if isinstance(action, str) and action in known:
                problem = _sub_step_problem(registry, action_name, action)
                if problem:
                    found.append((f"sub-step '{label}': {problem}", False))
                found.extend((f"sub-step '{label}': {m}", False) for m in _param_errors(
                    registry, action, _extra_of(raw), raw.get("element") or None,
                    raw.get("domain")))

            found.extend(_sub_step_errors(action, body_of(raw), known, registry))
    return found


def _sub_step_problem(registry, parent_name, child_name) -> str | None:
    from stepper.engine.flowcheck import sub_step_problem
    try:
        return sub_step_problem(registry.create(parent_name),
                                registry.create(child_name), child_name)
    except Exception:
        return None


def _extra_of(raw: dict):
    """
    A raw step's extra, as dict_to_step_config builds it. A non-object extra
    is returned as it is, so the check reports it rather than every required
    param as missing.
    """
    from stepper.engine.flowcheck import TOP_LEVEL
    if "extra" in raw:
        return raw["extra"]
    return {k: v for k, v in raw.items() if k not in TOP_LEVEL}


def _param_errors(registry, action_name, extra, element, domain) -> list[str]:
    from stepper.engine.flowcheck import step_issues
    try:
        action = registry.create(action_name)
    except Exception:
        return []
    return [i.message for i in step_issues(action, action_name,
                                           extra={} if extra is None else extra,
                                           element=element or None, domain=domain)
            if i.severity == "error"]


def _did_you_mean(name: str, known: list[str], limit: int = 3) -> str:
    """Suggest the closest registered action names, or '' when nothing is close."""
    matches = difflib.get_close_matches(name, known, n=limit, cutoff=0.6)
    return f" — did you mean {', '.join(repr(m) for m in matches)}?" if matches else ""
