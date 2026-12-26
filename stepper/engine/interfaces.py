"""
interfaces.py — Abstract base classes for the entire system.

Design Patterns used here:
  - Strategy      : ActionStrategy, ResolverStrategy
  - Template Method: BaseAction defines the skeleton; subclasses fill steps
  - Observer      : StepObserver for UI/logging callbacks
  - Factory       : ActionFactory, ResolverFactory

SOLID:
  I (ISP) — small focused interfaces, not one god-interface
  D (DIP) — everything depends on abstractions, not concretions
"""

from __future__ import annotations
import inspect
import types
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, ClassVar


@types.coroutine
def _pause():
    """Give the event loop one turn, which is when a cancelled run is told."""
    yield


def _require_class_attrs(cls, *names: str) -> None:
    """
    Fail at class-definition time when a concrete subclass forgot a constant.

    These constants used to be declared as `@property @abstractmethod`, which
    reads as "subclasses must provide this" but tells a type checker that the
    attribute is a property — so every subclass assigning a plain string was
    flagged twice, 128 errors in all, drowning the real findings. Declaring them
    as ClassVar types them correctly; this hook keeps the enforcement, and moves
    it earlier: a missing constant now raises on import rather than on the first
    instantiation.

    Abstract subclasses (GlueAction, and any other intermediate base) are
    skipped — they legitimately leave the constant to their own subclasses.
    """
    if inspect.isabstract(cls):
        return
    for name in names:
        if not getattr(cls, name, None):
            raise TypeError(
                f"{cls.__module__}.{cls.__qualname__} must define "
                f"{name!r} — it is required by {cls.__mro__[1].__name__}."
            )

# ──────────────────────────────────────────────────────────
# CONFIDENCE GATE THRESHOLDS
# CONFIDENCE_AUTO and CONFIDENCE_WARN are owned by poms/shared/constants.py
# (shared with the POM resolver helpers — single source of truth).
# Engine-only thresholds are declared here.
# ──────────────────────────────────────────────────────────
from stepper.engine.browser.human_behaviour import HumanBehaviour
from stepper.engine.reporter.redact import register_context_value
from poms.shared.constants import CONFIDENCE_AUTO, CONFIDENCE_WARN  # noqa: F401  (re-exported)

CONFIDENCE_SEMANTIC:    float = 0.80   # semantic resolver min score to count as match
CONFIDENCE_AI_PICK:     float = 0.70   # AI picker min score to accept a candidate
CONFIDENCE_DESCRIPTION: float = 0.40   # description-fallback resolver min similarity


# ──────────────────────────────────────────────────────────
# CONFIGURATION VALUE OBJECTS
# ──────────────────────────────────────────────────────────

# ──────────────────────────────────────────────────────────
# VALUE OBJECTS
# ──────────────────────────────────────────────────────────

@dataclass
class StepConfig:
    """Immutable config for one automation step."""
    action: str
    description: str = ""
    url: str = ""
    element: dict = field(default_factory=dict)
    input_value: str = ""
    wait_for: str = ""
    extra: dict = field(default_factory=dict)   # open bag for action-specific keys
    when: dict | None = None                    # optional condition — None means always run
    retry: int = 0                              # number of retries on failure (0 = no retry)
    retry_delay_ms: int = 1000                  # delay between retries in milliseconds
    continue_on_failure: bool = False           # if True, flow continues even when step fails
    skip_screenshot: bool = False               # if True, auto-screenshot is suppressed (useful inside for_each loops)
    heal: bool = True                           # set False to opt this step out of the healing loop
    heal_assert: dict | None = None             # optional post-heal assertion spec (url_contains, element_visible, …)
    domain: str | None = None                   # optional; must match the action's own domain (validated, never routed on)
    _explicit_when_null: bool = field(default=False, repr=False, kw_only=True)

    @property
    def has_when(self) -> bool:
        """Whether this step declares a guard, even if the raw value was null."""
        return self._explicit_when_null or self.when is not None


@dataclass
class ResolveResult:
    """Result of an element resolution attempt."""
    found: bool
    locator: Any = None          # Playwright Locator
    confidence: float = 0.0
    method: str = "none"

    @property
    def is_high_confidence(self) -> bool:
        return self.confidence >= CONFIDENCE_AUTO

    @property
    def is_acceptable(self) -> bool:
        return self.confidence >= 0.50


@dataclass
class StepResult:
    """Result of executing one step."""
    step: StepConfig
    status: str            # "passed" | "failed" | "skipped" | "warned" | "healed"
    error: str = ""
    skip_reason: str = ""  # populated only when status="skipped"; error stays empty
    screenshot: str = ""
    screenshots: list[str] = field(default_factory=list)  # all screenshots from multi-shot actions
    confidence: float = 0.0
    duration_ms: float = 0.0
    output: dict = field(default_factory=dict)  # step-produced data saved to results.json
    healed_element: dict | None = None          # {original, healed, annotated_screenshot}
    heal_attempts: int = 0                      # number of heal attempts made (0 = no healing needed)
    domain: str | None = None                   # which domain's session this step ran against


# ──────────────────────────────────────────────────────────
# EXECUTION CONTEXT
# ──────────────────────────────────────────────────────────

@dataclass
class ExecutionContext:
    """
    Typed shared state that flows between steps.

    Before: context["collected_items"] = urls   ← typo "collected_item" silently breaks things
    After:  context.collected_items = urls       ← typo caught by IDE / mypy immediately

    Named fields cover the four things actions actually share:
        collected_items  - URLs (or item dicts) produced by collect_items
        extracted_data   - items produced by extract_data
        paginated_data   - accumulated items produced by paginate
        counts           - named integer counters  e.g. {"count_before": 12}

    Note: Legacy page._collected_books is accessed by ForEachItemAction as a
    page-attribute fallback — not a typed field on this class.

    when_eval compatibility: implements get() and __contains__ so the
    condition evaluator requires zero changes.

    Domain swap: subclass ExecutionContext with extra typed fields for your
    own domain (e.g. GoodreadsContext, AmazonContext) and pass it into
    StepRunner.run(). The runner and all standard actions work unchanged.
    """

    collected_items: list[Any]        = field(default_factory=list)  # list[dict] with url/year, or list[str] for legacy
    extracted_data:  list[Any]       = field(default_factory=list)
    paginated_data:  list[Any]       = field(default_factory=list)
    counts:          dict[str, int]  = field(default_factory=dict)
    _data:           dict[str, Any]  = field(default_factory=dict, init=False, repr=False)

    # ClassVar — not treated as a dataclass field, not in __init__
    _NAMED: ClassVar[frozenset[str]] = frozenset(
        {"collected_items", "extracted_data", "paginated_data"}
    )

    # ── Type-safe count helpers ──────────────────────────────────────────────

    def set_count(self, key: str, value: int) -> None:
        """Store a named counter.  e.g. ctx.set_count("count_before", 12)"""
        self.counts[key] = value

    def get_count(self, key: str, default: int = 0) -> int:
        """Read a named counter safely."""
        return self.counts.get(key, default)

    def has_count(self, key: str) -> bool:
        return key in self.counts

    # ── Generic key-value store (used by StoreAction) ────────────────────────

    def store(self, key: str, value: Any) -> None:
        self._data[key] = value
        register_context_value(key, value)

    # ── when_eval / backward-compat dict-like API ────────────────────────────

    def get(self, key: str, default: Any = None) -> Any:
        """
        Dict-like get() so when_eval conditions work without changes.
        Checks named fields first, then counts, then generic store.
        """
        if key in self._NAMED:
            val = getattr(self, key)
            return val if val else default
        if key in self.counts:
            return self.counts[key]
        return self._data.get(key, default)

    def __contains__(self, key: str) -> bool:
        """Supports  'key in context'  checks in AssertCountAction."""
        if key in self._NAMED:
            return bool(getattr(self, key))
        return key in self.counts or key in self._data


# ──────────────────────────────────────────────────────────
# STRATEGY — Element Resolver
# ──────────────────────────────────────────────────────────

class ResolverStrategy(ABC):
    """
    Strategy pattern: each resolver knows ONE way to find an element.
    The cascade in ElementResolver tries them in priority order.
    """

    #: Lower = tried first.
    priority: ClassVar[int]

    #: Human-readable name for logging.
    name: ClassVar[str]

    def __init_subclass__(cls, **kwargs) -> None:
        super().__init_subclass__(**kwargs)
        _require_class_attrs(cls, "priority", "name")

    @abstractmethod
    async def collect(self, page, cfg: dict) -> list:
        """
        Returns a list of Playwright Locators matching cfg.
        Empty list = strategy cannot help here.
        """


# ──────────────────────────────────────────────────────────
# STRATEGY — Action
# ──────────────────────────────────────────────────────────

class ActionStrategy(ABC):
    """
    Strategy pattern: each action type (click, fill, navigate…)
    is a self-contained class.

    Template Method is applied inside execute():
      1. pre_execute  (hook — default no-op)
      2. _execute     (abstract — must implement)
      3. post_execute (hook — default no-op)

    read_only = True  → action does not mutate browser/server state.
                        Safe to run inside ParallelAction.
    read_only = False → action writes to DOM, server, or file system.
                        ParallelAction will refuse to run it.
    """

    read_only: ClassVar[bool] = False  # True when safe to parallelize

    #: Must match the "action" field in step JSON.
    action_name: ClassVar[str]

    #: The `extra` keys this action reads a list of *sub-steps* from, if any.
    #: Empty for everything that is not a dispatcher.
    #:
    #: PlanValidator uses it to decide what to validate as a nested step, and
    #: it has to be declared rather than guessed from the key name. `extra` is
    #: an open bag of action-specific keys and factory.py promises a new action
    #: needs "zero other changes", so a validator that assumes any `extra.steps`
    #: is executable would reject an action that uses the name for its own data.
    sub_step_keys: ClassVar[tuple[str, ...]] = ()

    #: True for a dispatcher whose sub-steps must all be read_only and act on
    #: its own domain (or none) — `parallel`, which runs them side by side and
    #: refuses the whole step otherwise. `validate` reads it so the refusal
    #: comes before the run instead of partway through it.
    sub_steps_read_only: ClassVar[bool] = False

    #: True when a passed run of this action leaves a logged-in session worth
    #: saving. The run saves the browser's storage state only if one did and
    #: the site persists sessions (``PERSIST_SESSION`` in its package). This
    #: used to be a hard-coded set of three action names in main.py.
    establishes_session: ClassVar[bool] = False

    #: Which domain's session this action acts on — the key StepRunner looks up
    #: in the run's SessionSet. Every browser action declares "web".
    #:
    #: None means session-agnostic: the action is handed None rather than
    #: whatever session happens to be open. An action that declared it needs
    #: nothing must not quietly come to depend on something. Only
    #: load_test_data and run_workflow qualify — `wait` looks session-free
    #: until you notice it waits on a selector.
    #:
    #: Glue actions do not set this: PageModule.register_actions() stamps it
    #: from the PageModule's own `domain`.
    domain: ClassVar[str | None] = None

    #: The keys this action reads from `step.extra`, as Param declarations
    #: (stepper/engine/params.py). The validator, catalog, JSON Schema, planner
    #: prompt and book are all generated from them;
    #: test_action_params_declared.py keeps them in step with `_execute`.
    #: None only on a class that has not been declared yet — the test refuses it.
    params: ClassVar[tuple] = None  # type: ignore[assignment]

    #: The top-level step fields this action reads besides action/description
    #: — "element", "url", "input_value", "wait_for". "element" is what lets a
    #: step carry an element cfg; a site or domain action never takes one.
    fields: ClassVar[tuple[str, ...]] = ()

    #: True when `extra` is deliberately open (run_workflow's vars, a JSON
    #: body): unknown keys are not reported.
    extra_open: ClassVar[bool] = False

    #: One complete step using this action, shown in the catalog and book.
    #: Every example is validated by the unit suite.
    example: ClassVar[dict | None] = None

    def __init_subclass__(cls, **kwargs) -> None:
        super().__init_subclass__(**kwargs)
        _require_class_attrs(cls, "action_name")

    async def execute(self, page, step: StepConfig, resolver,
                      context: "ExecutionContext | None" = None,
                      behaviour: "HumanBehaviour | None" = None) -> StepResult:
        """
        Template method — do NOT override this. Implement _execute() instead.

        Every action, engine-level or glue-level, runs through this one path so
        that pre_execute/post_execute hooks and context defaulting apply
        uniformly. `behaviour` is forwarded to _execute so glue actions can pass
        it into their POMs; engine actions that don't need it simply ignore it.
        """
        ctx = context if context is not None else ExecutionContext()
        # A cancelled run ends here, before the step acts. The runner pauses between the steps
        # of a flow, but the sub-steps of a loop follow each other without a pause.
        await _pause()
        await self.pre_execute(page, step)
        result = await self._execute(page, step, resolver, ctx, behaviour)
        await self.post_execute(page, step, result)
        return result

    @abstractmethod
    async def _execute(self, page, step: StepConfig, resolver,
                       context: "ExecutionContext",
                       behaviour: "HumanBehaviour | None" = None) -> StepResult:
        """Core logic — subclasses implement this."""

    async def pre_execute(self, page, step: StepConfig):
        """Hook: runs before _execute. Override for setup."""

    async def post_execute(self, page, step: StepConfig, result: StepResult):
        """Hook: runs after _execute. Override for teardown / screenshots."""


# ──────────────────────────────────────────────────────────
# STRATEGY — Reporter
# ──────────────────────────────────────────────────────────

class ReporterStrategy(ABC):
    """
    Strategy pattern: swap between Allure, JSON, HTML, console reporters.
    """

    @abstractmethod
    def start_suite(self, name: str): ...

    @abstractmethod
    def record_step(self, result: StepResult): ...

    @abstractmethod
    def finish_suite(self) -> str:
        """Returns path or summary string."""


# ──────────────────────────────────────────────────────────
# OBSERVER — Step lifecycle events
# ──────────────────────────────────────────────────────────

class StepObserver(ABC):
    """
    Observer pattern: UI, logger, and reporter all subscribe to step events
    without the runner knowing about them.
    """

    @abstractmethod
    def on_step_start(self, idx: int, step: StepConfig): ...

    @abstractmethod
    def on_step_done(self, idx: int, result: StepResult): ...

    @abstractmethod
    def on_log(self, message: str, level: str = "info"): ...


# ──────────────────────────────────────────────────────────
# FACTORY interfaces
# ──────────────────────────────────────────────────────────

class ActionFactory(ABC):
    """Factory: creates the right ActionStrategy for a given action name."""

    @abstractmethod
    def create(self, action_name: str) -> ActionStrategy: ...


class ResolverFactory(ABC):
    """Factory: builds the ordered list of ResolverStrategy instances."""

    @abstractmethod
    def build_cascade(self) -> list[ResolverStrategy]: ...


