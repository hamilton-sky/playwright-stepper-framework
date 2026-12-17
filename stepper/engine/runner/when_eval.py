"""
when_eval.py — Evaluates `when` conditions for StepRunner.

Each step can carry an optional `when` dict. If present, StepRunner calls
evaluate_when() before executing the action. If it returns False, the step
is skipped with status="skipped".

Conditions are a registry, not an if/elif ladder. Core owns the combinators
and the context predicates; anything that has to look at a *session* belongs
to a domain — `url_contains` and `element_exists` are the web domain's, in
domains/web/conditions.py, and an AWS domain could add `resource_exists`
without touching this file. See docs/universal-runner-plan.md §5.3, ticket T4.

Core conditions
---------------
{ "context_equals":        { "key": "count_before", "value": 0 } }
{ "context_key_exists":    "collected_items" }
{ "context_greater_than":  { "key": "gap", "value": 0 } }
{ "context_less_than":     { "key": "count", "value": 10 } }
{ "context_between":       { "key": "count", "min": 2, "max": 8 } }

Combinators (always available)
------------------------------
{ "not": <any condition> }
{ "all": [ <condition>, ... ] }
{ "any": [ <condition>, ... ] }

Examples in workflow JSON
--------------------------
Skip loop if nothing was collected:
  "when": { "context_key_exists": "collected_items" }

Combine (url_contains and element_exists come from the web domain):
  "when": { "all": [
    { "url_contains": "/account/login" },
    { "element_exists": "input[name='username']" }
  ]}

Unknown conditions
------------------
An unrecognised key used to fail OPEN: the evaluator logged a warning and ran
the step. A typo therefore ran a step that was meant to be guarded, which is
the one outcome a guard must never have. It is now an error, raised here and
caught by PlanValidator before a session is opened — so `validate` names the
bad key instead of a run silently doing the wrong thing.
"""

from __future__ import annotations

from functools import partial
import logging
from typing import Awaitable, Callable, Iterator

from stepper.engine.interfaces import ExecutionContext, StepConfig, StepResult
from stepper.engine.runner.interpolation import REFERENCE

logger = logging.getLogger(__name__)

#: Structural keys handled by the registry itself rather than by an evaluator.
COMBINATORS = ("not", "all", "any")

#: An evaluator: (session, spec, context) -> bool. `session` is whatever the
#: domain opened — a Page for the web domain — and most evaluators ignore it.
ConditionEvaluator = Callable[[object, object, ExecutionContext], Awaitable[bool]]
ConditionCheck = Callable[[object, bool], str | None]


class UnknownConditionError(ValueError):
    """Raised when a `when` clause names a condition no domain registered."""


class InvalidConditionError(ValueError):
    """Raised when a `when` clause has an invalid shape."""


class GuardFailure(StepResult):
    """A failed step whose action was never dispatched."""


class ConditionRegistry:
    """
    name -> (evaluator, domain), plus the combinators.

    Insertion order is the evaluation order: a condition dict carrying more
    than one recognised key is decided by whichever was registered first, which
    is what the if/elif ladder did by its own line order.

    Each condition records which domain's session it needs, so one `when` may
    name conditions from two domains at once:

        { "all": [ { "url_contains": "/receipt" },
                   { "db_row_exists": { "table": "orders" } } ] }

    The registry looks each session up and hands the evaluator that one object,
    which is why an evaluator's signature stays (session, spec, context) rather
    than taking the whole set and reaching into it. See M3 of
    docs/mixed-domain-plan.md.
    """

    def __init__(self, evaluators: dict[str, ConditionEvaluator] | None = None):
        # A plain dict of evaluators registers them all as domain-free.
        self._evaluators: dict[
            str, tuple[ConditionEvaluator, str | None, ConditionCheck | None]
        ] = {
            name: (fn, None, None) for name, fn in (evaluators or {}).items()
        }

    def register(self, name: str, evaluator: ConditionEvaluator,
                 domain: str | None = None, *,
                 check: ConditionCheck | None = None) -> "ConditionRegistry":
        """
        Add a condition. `domain` names the session it needs, or None when it
        reads only the ExecutionContext — which every core predicate does.
        """
        if name in COMBINATORS:
            raise ValueError(f"'{name}' is a combinator and cannot be overridden")
        self._evaluators[name] = (evaluator, domain, check)
        return self  # fluent, like ActionRegistry.register

    def extend(self, other: "ConditionRegistry") -> "ConditionRegistry":
        """
        Copy another registry's evaluators in, keeping their order.

        Two domains claiming the same condition name is refused rather than
        resolved last-wins, for the reason ActionRegistry.register refuses a
        duplicate action: names are one flat namespace, and the only symptom of
        a silent overwrite is a `when` clause quietly asking the wrong session.
        Re-adding the *same* evaluator under the same domain is fine — every
        domain's registry starts from core_conditions(), so merging several
        always re-adds the core predicates.
        """
        for name, entry in other._evaluators.items():
            existing = self._evaluators.get(name)
            if existing is not None and existing != entry:
                raise ValueError(
                    f"Condition '{name}' is already registered to domain "
                    f"{existing[1]!r}; {entry[1]!r} cannot claim it too. "
                    f"Condition names share one namespace across every domain."
                )
            self._evaluators[name] = entry
        return self

    def domain_of(self, name: str) -> str | None:
        """Which domain's session a registered condition needs."""
        entry = self._evaluators.get(name)
        return entry[1] if entry else None

    def names(self) -> list[str]:
        """Every recognised key, combinators included."""
        return sorted([*self._evaluators, *COMBINATORS])

    def describe(self) -> dict[str, dict]:
        """name -> {domain, doc}: the first paragraph of each evaluator's docstring."""
        out = {}
        for name, (evaluator, domain, _) in self._evaluators.items():
            doc = (evaluator.__doc__ or "").strip().split("\n\n")[0]
            out[name] = {"domain": domain, "doc": " ".join(doc.split())}
        return out

    def __contains__(self, name: object) -> bool:
        return name in self._evaluators or name in COMBINATORS

    def unknown_keys(self, condition) -> list[str]:
        """Every key in a condition tree that no evaluator or combinator claims."""
        return [detail for _, code, detail in self.problems(condition)
                if code == "unknown_condition"]

    def problems(self, condition, path: str = "when", *,
                 allow_references: bool = False) -> Iterator[tuple[str, str, str]]:
        """Check the whole tree, including branches evaluation can short-circuit."""
        if _is_reference(condition, allow_references):
            return
        if not isinstance(condition, dict):
            yield path, "bad_type", f"when must be an object (got {type(condition).__name__})"
            return
        for key, value in condition.items():
            where = f"{path}.{key}"
            if key == "not":
                yield from self.problems(value, where, allow_references=allow_references)
            elif key in ("all", "any"):
                if _is_reference(value, allow_references):
                    continue
                if not isinstance(value, list):
                    yield where, "bad_type", f"when.{key} must be a list of condition objects"
                    continue
                for i, sub in enumerate(value):
                    yield from self.problems(sub, f"{where}[{i}]",
                                             allow_references=allow_references)
            elif key not in self._evaluators:
                yield where, "unknown_condition", key
            else:
                check = self._evaluators[key][2]
                problem = check(value, allow_references) if check is not None else None
                if problem:
                    yield where, "bad_type", f"when.{key} {problem}"

    async def evaluate(self, condition: dict | None, context: ExecutionContext,
                       sessions=None) -> bool:
        """
        True → run the step. False → skip it.

        `sessions` is the run's SessionSet. A bare session is accepted too and
        wrapped, so a caller holding one object — a test, or the loop before
        routing existed — still works and every condition sees that object.

        An empty or absent condition is vacuously true, as it always was.
        """
        if condition is None:
            return True

        for path, code, detail in self.problems(condition):
            if code == "unknown_condition":
                raise UnknownConditionError(
                    f"{path}: Unknown when-condition {detail!r}. Registered: {self.names()}"
                )
            raise InvalidConditionError(f"{path}: {detail}")

        from stepper.engine.session import SessionSet
        if not isinstance(sessions, SessionSet):
            sessions = SessionSet.single(sessions)
        return await self._evaluate(condition, context, sessions)

    async def _evaluate(self, condition: dict, context: ExecutionContext, sessions) -> bool:
        if not condition:
            return True

        for name, (evaluator, domain, _) in self._evaluators.items():
            if name in condition:
                session = await sessions.get(domain)
                result = await evaluator(session, condition[name], context)
                if not isinstance(result, bool):
                    raise TypeError(f"when.{name} returned {type(result).__name__} instead of bool")
                logger.debug(f"when.{name} → {result}")
                return result

        if "not" in condition:
            result = not await self._evaluate(condition["not"], context, sessions)
            logger.debug(f"when.not → {result}")
            return result

        if "all" in condition:
            for sub in condition["all"]:
                if not await self._evaluate(sub, context, sessions):
                    logger.debug("when.all → False (short-circuit)")
                    return False
            logger.debug("when.all → True")
            return True

        for sub in condition["any"]:
            if await self._evaluate(sub, context, sessions):
                logger.debug("when.any → True (short-circuit)")
                return True
        logger.debug("when.any → False")
        return False


# ── Core evaluators ───────────────────────────────────────────────────────────
# None of these touches `session`: that is what makes them core.

async def _context_equals(session, spec, context: ExecutionContext) -> bool:
    """True when a stored value equals `value`: {"key": "status", "value": "done"}."""
    return context.get(spec.get("key", "")) == spec.get("value")


async def _context_key_exists(session, spec, context: ExecutionContext) -> bool:
    """True when the key is stored AND non-empty — None, [], 0 and "" are false: "collected_items"."""
    return bool(context.get(spec))


async def _context_greater_than(session, spec, context: ExecutionContext) -> bool:
    """True when a stored number is above `value` (missing counts as 0): {"key": "gap", "value": 0}."""
    actual = context.get(spec.get("key", ""), 0)
    return (actual if actual is not None else 0) > spec.get("value", 0)


async def _context_less_than(session, spec, context: ExecutionContext) -> bool:
    """True when a stored number is below `value` (missing counts as 0): {"key": "count", "value": 10}."""
    actual = context.get(spec.get("key", ""), 0)
    return (actual if actual is not None else 0) < spec.get("value", 0)


async def _context_between(session, spec, context: ExecutionContext) -> bool:
    """True when min <= the stored number <= max, ends included: {"key": "count", "min": 2, "max": 8}."""
    actual = context.get(spec.get("key", ""), 0)
    actual = actual if actual is not None else 0
    return spec.get("min", 0) <= actual <= spec.get("max", 0)


def check_condition_text(spec, _allow_references: bool) -> str | None:
    return None if isinstance(spec, str) and spec.strip() else "must be a non-empty string"


def _is_reference(value, allow_references: bool) -> bool:
    return allow_references and isinstance(value, str) and bool(REFERENCE.fullmatch(value.strip()))


def _context_operands(spec, allow_references: bool, *,
                      required: tuple[str, ...], numeric: bool = False) -> str | None:
    if _is_reference(spec, allow_references):
        return None
    if not isinstance(spec, dict):
        return "must be an object"
    if check_condition_text(spec.get("key"), allow_references):
        return "needs a non-empty string key"
    for name in required:
        if name not in spec:
            return f"needs a {name!r} field"
        value = spec[name]
        if numeric and not _is_reference(value, allow_references):
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                return f"{name!r} must be a number"
    return None


_EQUALS_OPERANDS = partial(_context_operands, required=("value",))
_COMPARISON_OPERANDS = partial(_context_operands, required=("value",), numeric=True)
_BETWEEN_OPERANDS = partial(_context_operands, required=("min", "max"), numeric=True)


def core_conditions() -> ConditionRegistry:
    """
    The conditions every domain has, in the order the old ladder tried them.

    A domain with no session to inspect — see stepper/domains/noop/ — needs
    nothing beyond these.
    """
    return (
        ConditionRegistry()
        .register("context_equals", _context_equals, check=_EQUALS_OPERANDS)
        .register("context_key_exists", _context_key_exists, check=check_condition_text)
        .register("context_greater_than", _context_greater_than, check=_COMPARISON_OPERANDS)
        .register("context_less_than", _context_less_than, check=_COMPARISON_OPERANDS)
        .register("context_between", _context_between, check=_BETWEEN_OPERANDS)
    )


async def evaluate_when(condition: dict, context: ExecutionContext, page=None,
                        conditions: ConditionRegistry | None = None) -> bool:
    """
    Evaluate a when-condition against current state.

    `conditions` defaults to the core registry, so a caller that wants
    `url_contains` or `element_exists` passes the web domain's registry —
    domains.web.conditions.web_conditions().
    """
    registry = conditions if conditions is not None else core_conditions()
    return await registry.evaluate(condition, context, page)


async def guard_result(step: StepConfig, context: ExecutionContext, sessions=None,
                       conditions: ConditionRegistry | None = None) -> StepResult | None:
    """Return a failed or skipped result when the guard prevents dispatch."""
    if not step.has_when:
        return None
    registry = conditions if conditions is not None else core_conditions()
    try:
        if step.when is None:
            raise InvalidConditionError("when must be an object (got null)")
        allowed = await registry.evaluate(step.when, context, sessions)
    except Exception as exc:
        # Driver and plugin exceptions can include selectors, SQL or values
        # from context. Keep those out of step results and run logs.
        detail = (str(exc) if isinstance(exc, (UnknownConditionError, InvalidConditionError))
                  else type(exc).__name__)
        return GuardFailure(
            step=step, status="failed",
            error=f"when could not be evaluated, so the step was not run: {detail}",
        )
    if not allowed:
        return StepResult(step=step, status="skipped",
                          skip_reason="when evaluated to false")
    return None
