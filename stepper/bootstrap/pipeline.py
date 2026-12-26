"""
pipeline.py — the run pipeline: RunConfig → prepare_run → build_pipeline →
execute_pipeline, plus planning (plan_report, validate_plan), the data-row
runner and heal-apply.

It used to be the body of stepper/main.py, which is now only the entry point.
cli.py owns how a person drives this module; BrightSky's PipelineExecutor
drives it directly.
"""

from __future__ import annotations
import importlib
import json
import re
import logging
import os
import time
import uuid
from contextlib import ExitStack, asynccontextmanager, contextmanager
from dataclasses import dataclass, field, replace
from itertools import product
from pathlib import Path
from typing import Any

from stepper.bootstrap.settings  import load_env, load_run_settings  # noqa: F401  (cli.py calls pipeline.load_env)
from stepper.bootstrap.infra     import build_resolver, register_all_sites
from stepper.bootstrap.discovery import SHARED, component_dir, components, site_of
from stepper.bootstrap.project   import artifacts_dir
from stepper.bootstrap.reporting import build_reporters, serve_allure
import stepper.domains.web.session  # noqa: F401  (importing it registers the "web" domain)
from stepper.engine.reporter.redact import (
    RedactingFormatter, current_values, form_scope, masked, redact_output, register_form_fields,
)
from stepper.engine.reporter.run_report_reporter import step_snapshot
from stepper.engine.domain       import DomainNotReadyError, domain_names, get_domain
from stepper.engine.session      import SessionSet

from stepper.engine.actions.factory      import build_default_registry
from stepper.engine.actions.sub_step_mixin import SubStepRunnerMixin
from stepper.engine.runner.when_eval   import ConditionRegistry, core_conditions
from stepper.engine.planner.domains      import domains_in_step, domains_used
from stepper.engine.planner.validator    import PlanValidator
from stepper.engine.actions.strategies   import RunWorkflowAction
from stepper.engine.runner.step_runner   import StepRunner, LoggingObserver

logger = logging.getLogger(__name__)

_stepper_root = Path(__file__).resolve().parents[1]


def _extract_site(workflow_path: str | None) -> str:
    """The site a workflow lives in — see bootstrap.discovery.site_of."""
    return site_of(workflow_path)


def _site_persists_session(site: str) -> bool:
    """Whether a site keeps its logged-in session: ``PERSIST_SESSION`` in its package."""
    if site == SHARED:
        return False
    component = next((c for c in components(_stepper_root) if c.name == site), None)
    if component is None:
        return False
    try:
        package = importlib.import_module(component.package)
    except ImportError:
        return False
    return bool(getattr(package, "PERSIST_SESSION", False))


def _build_ci_summary(results, workflow_path, drift_score: float | None, duration_s: float) -> dict:
    """Build structured JSON summary for --ci output."""
    steps = []
    for r in results:
        steps.append({
            "description": r.step.description,
            "action":      r.step.action,
            "status":      r.status,
            "duration_ms": r.duration_ms,
            "confidence":  r.confidence,
            "error":       r.error or None,
        })
    passed  = sum(1 for r in results if r.status == "passed")
    failed  = sum(1 for r in results if r.status == "failed")
    healed  = sum(1 for r in results if r.status == "healed")
    skipped = sum(1 for r in results if r.status == "skipped")

    return {
        "workflow":    workflow_path,
        "total_steps": len(results),
        "passed":      passed,
        "failed":      failed,
        "healed":      healed,
        "skipped":     skipped,
        "duration_s":  round(duration_s, 3),
        "drift_score": drift_score,
        "steps":       steps,
    }


# ──────────────────────────────────────────────────────────────────────────────
# RUN CONFIGURATION
# ──────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class RunConfig:
    """
    Everything one run needs to know, as a single value object.

    Replaces the twelve keyword arguments that used to thread through run(), and
    owns the derivations (site name, artifact paths, run label) that were
    previously recomputed inline at four separate points.
    """

    workflow_path: str | None = None
    task: str | None = None
    headless: bool = True
    allure_serve: bool = False
    record_video: bool = False
    variables: dict | None = None
    max_heal_attempts: int = 0
    #: Heal each step in the strict rung order (free embed_direct, cheap twice,
    #: big). Off for `run --heal N`; only the BrightSky executors set it.
    strict_heal_order: bool = False
    use_heal_cache: bool = True
    shadow: bool = False
    ci: bool = False
    ci_output: str | None = None
    #: `run --screenshots`: "every" step, or only "failures" (failed or healed).
    screenshots: str = "every"
    #: `run --slow-mo MS`: overrides the site's slow_mo for this run; None keeps it.
    slow_mo_ms: int | None = None
    #: Which domain opens this run's session. Every shipped site is a browser
    #: site; a non-web workflow names its own. See engine/domain.py.
    domain: str = "web"
    #: `run --approved`: a stepper.protected.ApprovedFlow. Its steps are the plan, and only
    #: the actions protected mode allows are registered.
    approved: Any = None

    def __post_init__(self) -> None:
        if not self.workflow_path and not self.task and self.approved is None:
            raise ValueError("Provide --workflow or --task")

    @property
    def site(self) -> str:
        """Site directory name, derived from the workflow path ('shared' for --task)."""
        return _extract_site(self.workflow_path)

    @property
    def run_label(self) -> str:
        if self.approved is not None:
            return self.approved.name
        return Path(self.workflow_path).stem if self.workflow_path else "task"

    @property
    def suite_name(self) -> str:
        return self.workflow_path or self.task or self.run_label

    @property
    def base_dir(self) -> Path:
        """Directory that relative run_workflow paths resolve against."""
        return Path(self.workflow_path).parent if self.workflow_path else Path.cwd()

    def artifact_path(self, filename: str) -> Path:
        """Path inside this run's own site artifacts directory."""
        return artifacts_dir(self.site, component_dir(_stepper_root, self.site)) / filename

    @property
    def storage_state_path(self) -> Path | None:
        """
        Where this site's logged-in session is persisted, or None.

        Only OpenLibrary needs saved sessions; SauceDemo and phpTravels log in
        fresh each run.
        """
        return (
            self.artifact_path("storage_state.json")
            if _site_persists_session(self.site)
            else None
        )


@dataclass
class PreparedRun:
    """
    A planned, validated run — everything assembled that does not need a browser.

    Building this is cheap and side-effect-free apart from creating the report
    directories, so a caller can validate a workflow without paying for a
    browser launch.
    """

    cfg: RunConfig
    steps: list
    settings: Any
    resolver: Any
    reporter: Any
    test_reporter: Any
    registry: Any
    screenshots_dir: Path
    subflow_action: RunWorkflowAction
    #: Domains this run will open a session for, primary included (M5).
    domains: list = field(default_factory=list)
    #: The `when` vocabulary of every domain above, merged (M6). The run
    #: evaluates against exactly what the plan was validated against.
    conditions: Any = None
    form_values: set[str] = field(default_factory=set, repr=False)


@dataclass
class Pipeline:
    """A prepared run bound to an open session — ready to execute, not yet executed."""

    prepared: PreparedRun
    runner: StepRunner
    context: Any
    page: Any
    #: The primary domain's adapter, for callers that want just that one.
    session: Any = None
    #: Every domain's session, keyed by name. Closing the run means closing this.
    sessions: Any = None

    @property
    def cfg(self) -> RunConfig:
        return self.prepared.cfg

    @property
    def steps(self) -> list:
        return self.prepared.steps


# ──────────────────────────────────────────────────────────────────────────────
# ASSEMBLY — each step of what used to be run()'s opening 100 lines
# ──────────────────────────────────────────────────────────────────────────────

def plan_steps(cfg: RunConfig) -> list:
    """Turn a workflow file or a natural-language task into StepConfigs."""
    if cfg.approved is not None:
        from stepper.engine.utils import dict_to_step_config
        return [dict_to_step_config(step) for step in cfg.approved.steps]
    if cfg.workflow_path:
        from stepper.engine.planner.planner import JsonFilePlanner
        planner = JsonFilePlanner(cfg.workflow_path, variables=cfg.variables)
    else:
        from stepper.engine.planner.planner import ClaudePlanner
        planner = ClaudePlanner()

    steps = planner.plan(cfg.task or "")
    logger.info(f"Planned {len(steps)} steps")
    return steps


def build_settings(cfg: RunConfig):
    """Load this run's own site's settings, and point storage state at it."""
    return load_run_settings(cfg.site)._replace(storage_state_path=cfg.storage_state_path)


def wrap_for_shadow(cfg: RunConfig, resolver):
    """Wrap a resolver so every strategy also runs in the background, logging drift."""
    from stepper.engine.resolvers.shadow_runner import ShadowRunner, DriftLog
    from stepper.engine.resolvers.element_resolver import DefaultResolverFactory

    drift_path = cfg.artifact_path("drift_log.json")
    logger.info("👁  Shadow mode enabled — drift log → %s", drift_path)
    return ShadowRunner(resolver, DefaultResolverFactory().build_cascade(), DriftLog(drift_path))


def resolve_screenshots_dir(cfg: RunConfig, test_reporter) -> Path:
    """
    Where auto-screenshots land: the per-test report dir, else the site's own
    artifacts folder.

    The fallback used to be hardcoded to openlibrary, so a SauceDemo run without
    a test reporter wrote its screenshots into another site's directory.
    """
    if test_reporter is not None and hasattr(test_reporter, "open"):
        # Make the run's report folder now. It used to appear only when the
        # suite started, after this ran, so this always took the fallback and
        # no screenshot ever reached the report.
        test_reporter.open()
    if test_reporter and test_reporter.manager.current_test_dir:
        return test_reporter.manager.get_screenshots_dir()
    return cfg.artifact_path("screenshots")


def build_action_registry(cfg: RunConfig, settings, screenshots_dir: Path):
    """Engine actions plus every site's glue actions, or only the approved ones."""
    if cfg.approved is not None:
        from stepper import protected
        return protected.registry()
    from poms.shared.driver import PlaywrightBrowserLauncher

    launcher = PlaywrightBrowserLauncher(
        headless=cfg.headless,
        storage_state_path=(
            Path(str(settings.storage_state_path)) if settings.storage_state_path else None
        ),
    )
    registry = build_default_registry(
        screenshots_dir=screenshots_dir,
        browser_launcher=launcher,
    )
    register_all_sites(registry, _stepper_root, screenshots_dir=screenshots_dir)
    return registry


def register_domains() -> None:
    """
    Register every domain without building a run's action registry.

    A domain is registered by its folder's register(), alongside its actions;
    a throwaway registry takes the actions. register_domain accepts the same
    Domain object again, so calling this before prepare_run is harmless.
    """
    from stepper.engine.actions.factory import ActionRegistry

    register_all_sites(ActionRegistry(), _stepper_root)


def plan_conditions(cfg: RunConfig, steps, registry) -> ConditionRegistry:
    """
    The `when` vocabulary of every domain this plan uses, merged.

    Not just the primary domain's. A mixed workflow's db step may be guarded by
    a db-tagged condition while the run's primary domain is the browser, and
    until M6 that clause was rejected at plan time as an unknown condition —
    the merge was the one piece M3's domain-tagged registry never got, because
    the browser was the only domain with conditions to tag.

    `ConditionRegistry.evaluate` already looks each condition's domain up in the
    run's SessionSet, so merging is all that was missing: the routing was built
    in M3 and the sessions in M2.

    Only domains the plan actually uses are merged. A condition belonging to a
    domain this workflow never touches stays unknown, which keeps the
    did-you-mean useful and keeps a typo from resolving to some other domain's
    vocabulary.
    """
    merged = core_conditions()
    for name in plan_domains(cfg, steps, registry):
        merged.extend(get_domain(name).conditions())
    return merged


def build_healer(cfg: RunConfig, registry):
    """
    An AiHealer whenever healing was asked for, else None.

    Deliberately *not* gated on an API key. The cascade's cheapest rung —
    DOMSnapshotCascade resolving the element uniquely above 0.85 — synthesises a
    healed cfg from the element's own attributes and returns it before AiHealer
    touches a provider. That rung is the whole point of the embed-first design
    and it costs nothing, so requiring a paid key to reach it disabled the free
    path along with the paid one.

    Without a key the expensive rungs simply fail per-step: AIService raises
    once every provider is unconfigured, StepRunner's heal loop catches it, and
    that heal is reported as failed. The step is no worse off than it was with
    healing switched off entirely, and any step the embeddings can resolve is
    now healed for free.
    """
    if cfg.max_heal_attempts <= 0:
        return None

    from stepper.engine.ai.service import AIService
    from stepper.engine.healer.ai_healer import AiHealer
    from stepper.engine.planner.schema_extractor import ActionSchemaExtractor

    has_provider = any(
        os.getenv(k) for k in ("ANTHROPIC_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY")
    )
    if has_provider:
        logger.info(f"⚕ Self-healing enabled (max {cfg.max_heal_attempts} attempt(s) per step)")
    else:
        logger.warning(
            "⚕ Self-healing enabled without an LLM API key — only the embed-direct "
            "rung can heal (0 tokens). Steps needing an AI pick will fail to heal. "
            "Set GROQ_API_KEY / GEMINI_API_KEY / ANTHROPIC_API_KEY for the full cascade."
        )

    return AiHealer(
        action_schema=ActionSchemaExtractor.extract(registry),
        ai_service=AIService(),
    )


def build_validated_registry(cfg: RunConfig, settings, screenshots_dir: Path, steps):
    """
    Build the complete action registry and check the plan against it.

    Shared by prepare_run and plan_report so a workflow that passes `validate`
    cannot be rejected at run time by a differently-built registry — and, since
    M6, returns the merged condition registry for the same reason: the run must
    evaluate `when` against exactly what the plan was validated against.
    """
    registry = build_action_registry(cfg, settings, screenshots_dir)

    # Registered unbound: run_workflow needs the runner, which needs a page.
    # Binding is deferred so the plan can be validated before a browser exists.
    subflow_action = RunWorkflowAction(base_dir=cfg.base_dir)
    if cfg.approved is None:
        registry.register(subflow_action)

    # Conditions are resolved here rather than inside build_action_registry
    # because the merge needs the plan: which domains it uses decides which
    # vocabularies apply. Nested and parallel steps use the same vocabulary
    # as top-level steps.
    conditions = plan_conditions(cfg, steps, registry)
    for _name, action in registry.items():
        if isinstance(action, SubStepRunnerMixin):
            action.set_conditions(conditions)

    PlanValidator.validate(steps, registry, conditions, domains=domain_names())
    return registry, subflow_action, conditions


@dataclass(frozen=True)
class PlanReport:
    """
    What can be learned about a workflow without opening anything (M5).

    `domains` is every domain the run would open a session for. `missing` maps
    a domain to what its preflight says is absent here, and is empty when every
    one of them is ready.

    The split matters: a plan is either well-formed or it is not, and that does
    not depend on which machine is asking. Whether this machine has a browser,
    a database or a set of credentials does. So `validate` reports `missing`
    and still calls the workflow valid, while `run` refuses to start.
    """

    steps: list
    domains: list
    missing: dict

    @property
    def ready(self) -> bool:
        return not self.missing


def _catalog_registry():
    """Every registered action, for reading domains before a run is built."""
    from stepper.engine.catalog import full_registry
    return full_registry(_stepper_root)


def plan_domains(cfg: RunConfig, steps, registry) -> list[str]:
    """
    Every domain this run opens a session for.

    The primary is always in the list even when no step names it: build_pipeline
    opens it eagerly, which for a web run is the moment the browser launches.
    """
    return sorted({primary_domain(cfg, steps, registry), *domains_used(steps, registry)})


def primary_domain(cfg: RunConfig, steps, registry) -> str:
    """
    The domain this run opens eagerly: the first one a step acts on.

    A workflow used to name it with a top-level ``"domain"`` key, which then
    went stale whenever a flow's work moved to another domain partway through —
    db_web_mixed declared "web" and began with a db step. Every action already
    declares its domain, so the steps say it. `validate` now warns on the key
    and nothing reads it. A plan of only session-agnostic steps keeps
    cfg.domain.
    """
    for step in steps:
        for _action, domain in domains_in_step(step, registry):
            if domain:
                return domain
    return cfg.domain


def preflight_domains(cfg: RunConfig, settings, domains) -> dict[str, list[str]]:
    """
    Ask each domain what it is missing here. Empty dict means all are ready.

    A preflight that raises is reported rather than propagated: one domain's
    broken check must not stop the others being asked, and `validate` over
    every workflow must not die on the first.
    """
    missing: dict[str, list[str]] = {}
    for name in domains:
        try:
            reasons = list(get_domain(name).preflight(cfg, settings) or [])
        except Exception as exc:
            reasons = [f"preflight raised {type(exc).__name__}: {exc}"]
        if reasons:
            missing[name] = reasons
    return missing


def plan_report(cfg: RunConfig, settings=None) -> PlanReport:
    """
    Plan, validate and preflight with no browser and no directories created.

    Pass `settings` when reporting on many workflows in a row — loading them is
    what emits the provider-key warnings, and once is enough.

    Raises PlanValidationError when the plan is bad. An unready domain is not a
    bad plan: it lands in `missing` and the caller decides (see PlanReport).
    """
    settings = settings if settings is not None else build_settings(cfg)
    steps    = plan_steps(cfg)
    registry, _, _ = build_validated_registry(
        cfg, settings, cfg.artifact_path("screenshots"), steps,
    )
    domains = plan_domains(cfg, steps, registry)
    return PlanReport(
        steps=steps,
        domains=domains,
        missing=preflight_domains(cfg, settings, domains),
    )


def validate_plan(cfg: RunConfig, settings=None) -> list:
    """
    The steps of a valid plan, or PlanValidationError.

    Kept as the narrow answer for callers that only want "is this workflow
    well-formed?". `plan_report` is the same work with the domains and their
    readiness attached.
    """
    return plan_report(cfg, settings).steps


def prepare_run(cfg: RunConfig, resolver=None) -> PreparedRun:
    """
    Plan and validate a run without launching a browser.

    Everything here is browser-free, so an invalid workflow is rejected before
    any expensive resource is opened — and a caller that only wants to check a
    plan can stop after this call.
    """
    values = current_values()
    if values is None:
        values = set()
    with form_scope(values):
        return _prepare_run(cfg, resolver, values)


def _prepare_run(cfg: RunConfig, resolver, values: set[str]) -> PreparedRun:
    register_form_fields(cfg.variables)
    steps = plan_steps(cfg)
    snapshots = [step_snapshot(step) for step in steps]
    register_form_fields(snapshots)
    settings = build_settings(cfg)

    if resolver is None:
        resolver = build_resolver(settings.use_visual_ai)
    if cfg.shadow:
        resolver = wrap_for_shadow(cfg, resolver)

    reporter, test_reporter = build_reporters(
        cfg.run_label, settings.browser, cfg.headless, _stepper_root,
        allure=cfg.approved is None,
    )
    test_reporter.run_options = run_options(cfg, settings)

    # The report directory is made here (resolve_screenshots_dir), so a run
    # refused below must not leave an empty one behind for list_runs to show.
    try:
        screenshots_dir = resolve_screenshots_dir(cfg, test_reporter)
        screenshots_dir.mkdir(parents=True, exist_ok=True)

        registry, subflow_action, conditions = build_validated_registry(
            cfg, settings, screenshots_dir, steps
        )

        # Every domain this run will open, checked before any of them opens. A
        # missing browser or absent credential is cheaper to learn here than eight
        # steps in, and the message names the domain rather than the symptom (M5).
        cfg     = replace(cfg, domain=primary_domain(cfg, steps, registry))
        domains = plan_domains(cfg, steps, registry)
        missing = preflight_domains(cfg, settings, domains)
        if missing:
            raise DomainNotReadyError(_not_ready_message(missing), missing)
    except BaseException:
        if test_reporter is not None:
            test_reporter.discard()
        raise

    # After every refusal above, so a refused run leaves no folder behind.
    if test_reporter is not None and hasattr(test_reporter, "save_flow"):
        test_reporter.save_flow(cfg.run_label, redact_output(masked(snapshots)))

    return PreparedRun(
        cfg=cfg, steps=steps, settings=settings, resolver=resolver,
        reporter=reporter, test_reporter=test_reporter, registry=registry,
        screenshots_dir=screenshots_dir, subflow_action=subflow_action,
        domains=domains, conditions=conditions, form_values=values,
    )


def _not_ready_message(missing: dict) -> str:
    lines = [f"{len(missing)} domain(s) this workflow needs are not ready here:"]
    for name, reasons in missing.items():
        lines.extend(f"  {name}: {reason}" for reason in reasons)
    return "\n".join(lines)


def build_session(prepared: PreparedRun, shared=None):
    """
    Ask this run's domain for an unopened session.

    Building it is free — nothing is launched until build_pipeline opens it —
    so a caller can decide on a domain without paying for it.
    """
    cfg = prepared.cfg
    return get_domain(cfg.domain).session(
        cfg, prepared.settings, prepared.test_reporter, shared=shared,
    )


def build_session_set(prepared: PreparedRun, shared=None) -> SessionSet:
    """
    An unopened session for every registered domain, keyed by name.

    Every domain gets an adapter because constructing one is free and opening
    is lazy: a web run that never reaches a non-web step never opens anything
    but the browser. What this buys is that a workflow may name a step from
    another domain — which the shared action registry has always allowed — and
    get that domain's session rather than whatever the run happened to open.

    `shared` belongs to the primary domain only. It is how run_data_rows
    reuses one browser across rows; a secondary domain has no rows to share.
    """
    cfg = prepared.cfg
    try:
        adapters = {
            name: get_domain(name).session(
                cfg, prepared.settings, prepared.test_reporter,
                shared=shared if name == cfg.domain else None,
            )
            for name in domain_names()
        }
    except BaseException:
        # No `sessions` exists for the caller to hand to close_run, so free the
        # run folder's lock (taken by prepare_run) here before the error goes on.
        test_reporter = getattr(prepared, "test_reporter", None)
        if test_reporter is not None:
            test_reporter.release()
        raise
    return SessionSet(adapters, primary=cfg.domain)


async def build_pipeline(prepared: PreparedRun, session, observers=None) -> Pipeline:
    """
    Open a session and bind a prepared run to it.

    Split out of run() so callers that are not the CLI — a test, a server, a UI —
    can hold the runner and drive it directly. `observers` are added alongside
    the default LoggingObserver, which is how a UI streams step events.

    Takes either a SessionSet — the normal path — or a single SessionAdapter,
    which is wrapped in a set holding every other domain lazily. Either way the
    primary domain opens here, at the same moment the browser always launched.

    The caller owns the sessions' lifetime: this opens the primary, and whoever
    passed the set in is responsible for `await close_run(prepared, sessions)`.
    """
    cfg = prepared.cfg
    if isinstance(session, SessionSet):
        sessions = session
        primary  = None
    else:
        adapters = {name: get_domain(name).session(cfg, prepared.settings,
                                                   prepared.test_reporter, shared=None)
                    for name in domain_names() if name != cfg.domain}
        sessions = SessionSet({**adapters, cfg.domain: session}, primary=cfg.domain)
        primary = session
    target = await sessions.get(cfg.domain)

    heal_cache = None
    if cfg.workflow_path and cfg.use_heal_cache:
        from stepper.engine.healer.heal_cache import HealCache
        heal_cache = HealCache(cfg.artifact_path("heal_cache.json"))
    elif cfg.workflow_path:
        logger.info("⚕ Heal cache disabled — every heal goes through the cascade")

    # Dispatchers route their sub-steps by domain too, so they need the set.
    # Late-bound for the same reason conditions are: an action is registered
    # once at startup, a SessionSet belongs to one run.
    for _name, action in prepared.registry.items():
        if isinstance(action, SubStepRunnerMixin):
            action.set_sessions(sessions)

    runner = StepRunner(
        sessions=sessions,
        action_factory=prepared.registry,
        resolver=prepared.resolver,
        reporter=prepared.reporter,
        screenshots_dir=prepared.screenshots_dir,
        healer=build_healer(cfg, prepared.registry),
        max_heal_attempts=cfg.max_heal_attempts,
        strict_heal_order=cfg.strict_heal_order,
        cache=heal_cache,
        # Every domain's hooks, keyed by domain. A step runs its own domain's
        # and no others, so the browser's screenshot hook never reaches a
        # session that is not a page.
        hooks={name: _domain_hooks(name, prepared.screenshots_dir, cfg.screenshots)
               for name in domain_names()},
        conditions=(prepared.conditions
                    if prepared.conditions is not None
                    else get_domain(cfg.domain).conditions()),
    )
    runner.add_observer(LoggingObserver())
    for observer in observers or ():
        runner.add_observer(observer)

    prepared.subflow_action.bind(runner.run)

    return Pipeline(prepared=prepared, runner=runner,
                    context=getattr(primary, "context", None),
                    page=target, session=primary, sessions=sessions)


# ──────────────────────────────────────────────────────────────────────────────
# EXECUTION
# ──────────────────────────────────────────────────────────────────────────────

def _note_problem(prepared: PreparedRun, exc: BaseException) -> None:
    """Tell the report what went wrong outside the steps, with this run's secrets hidden."""
    test_reporter = getattr(prepared, "test_reporter", None)
    if test_reporter is not None:
        secrets = (current_values() or set()) | (getattr(prepared, "form_values", None) or set())
        with form_scope(secrets):
            test_reporter.note_problem(exc)


async def close_run(prepared: PreparedRun, sessions) -> None:
    """Close the sessions, write finished.json, then free the run folder's lock.

    The last two happen even if closing raised; finished.json then says so.

    Every caller of `prepare_run` ends its run with this, so a folder does not
    read as running for the rest of a long-lived process.
    """
    try:
        await sessions.close_all()
    except BaseException as exc:
        _note_problem(prepared, exc)
        raise
    finally:
        test_reporter = getattr(prepared, "test_reporter", None)
        if test_reporter is not None:
            try:
                test_reporter.finish()
            finally:
                test_reporter.release()


@contextmanager
def _tee_logs_to_run_file(test_reporter):
    """Mirror DEBUG-level logging into the per-test run.log for the duration."""
    handler = None
    if test_reporter and test_reporter.manager.current_test_dir:
        log_path = test_reporter.manager.current_test_dir / "logs" / "run.log"
        handler = logging.FileHandler(log_path, encoding="utf-8")
        handler.setLevel(logging.DEBUG)   # file gets DEBUG; console stays INFO
        handler.setFormatter(RedactingFormatter(logging.Formatter(
            "%(asctime)s | %(levelname)s | %(name)s | %(message)s", datefmt="%H:%M:%S"
        )))
        values = current_values()
        handler.addFilter(lambda record: current_values() is values)
        logging.getLogger().addHandler(handler)
    try:
        yield
    finally:
        # Previously only removed on the happy path, so a failing run leaked the
        # handler and every later run wrote into the first run's log file.
        if handler:
            logging.getLogger().removeHandler(handler)
            handler.close()


@asynccontextmanager
async def _logged_run(prepared: PreparedRun, sessions):
    with ExitStack() as logs:
        try:
            logs.enter_context(_tee_logs_to_run_file(prepared.test_reporter))
            yield
        except BaseException as exc:
            _note_problem(prepared, exc)
            raise
        finally:
            await close_run(prepared, sessions)


def _write_ci_summary(cfg: RunConfig, results, drift_score: float | None, duration_s: float,
                      size_runs: list | None = None) -> None:
    summary = _build_ci_summary(results, cfg.workflow_path, drift_score, duration_s)
    if size_runs:
        summary["viewports"] = [
            {"name": run.name, "viewport": str(run.size), "total_steps": len(run.results),
             "failed": run.failed, "report_dir": str(run.report_dir) if run.report_dir else None}
            for run in size_runs]
    rendered = json.dumps(redact_output(summary), indent=2)
    print(rendered)
    if cfg.ci_output:
        # Create the parent dir first: on a failing run nothing else has
        # written to reports/ yet, and a FileNotFoundError here would
        # discard the very summary that explains the failure.
        out_path = Path(cfg.ci_output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
        logger.info(f"CI summary written to {cfg.ci_output}")


def _establishes_session(action_name: str, registry) -> bool:
    try:
        return bool(getattr(registry.create(action_name), "establishes_session", False))
    except Exception:
        return False


async def _save_session_if_logged_in(cfg: RunConfig, settings, context, results,
                                     registry) -> None:
    if not settings.storage_state_path:
        return
    if not any(_establishes_session(r.step.action, registry) for r in results):
        logger.debug("Skipping storage_state write — no login action ran")
        return
    if context is None:
        logger.warning("Login ran but no browser context is open — session not saved")
        return
    Path(str(settings.storage_state_path)).parent.mkdir(parents=True, exist_ok=True)
    await context.storage_state(path=str(settings.storage_state_path))
    logger.info(f"Session saved to {settings.storage_state_path}")


async def execute_pipeline(pipeline: Pipeline) -> list:
    """Run the planned steps and write out everything the run produced."""
    with form_scope(pipeline.prepared.form_values):
        try:
            results, _, _ = await _execute_pipeline(pipeline)
        except BaseException as exc:
            # Noted here too: BrightSky calls this and close_run, not _logged_run.
            _note_problem(pipeline.prepared, exc)
            raise
    return results


async def _execute_pipeline(pipeline: Pipeline, *, data_row: bool = False) -> tuple[list, float, float | None]:
    """Return step results, runner time and the drift score at suite completion."""
    cfg      = pipeline.cfg
    prepared = pipeline.prepared

    prepared.reporter.start_suite(cfg.suite_name)

    started = time.monotonic()
    results, _ = await pipeline.runner.run(pipeline.steps)
    duration_s = time.monotonic() - started

    prepared.reporter.finish_suite()

    # A pending shadow comparison can report a disagreement when its page closes.
    drift_log = getattr(prepared.resolver, "_drift_log", None)
    recent = drift_log.latest(1) if cfg.ci and drift_log is not None else []
    drift_score = recent[0].get("drift_score") if recent else None
    if cfg.ci and not data_row:
        _write_ci_summary(cfg, results, drift_score, duration_s)

    if cfg.shadow and drift_log is not None:
        drift_log.flush()

    await _save_session_if_logged_in(cfg, prepared.settings, _browser_context(pipeline),
                                     results, prepared.registry)
    return results, duration_s, drift_score


def _browser_context(pipeline: Pipeline):
    """
    The web session's browser context, read after the run rather than at build.

    `Pipeline.context` is fixed when the pipeline is built, and `run()` passes a
    SessionSet, which leaves it None — and the web session may not open until a
    later step anyway. A login step then made `_save_session_if_logged_in` call
    `None.storage_state`. Asking the set for the web adapter now covers both.
    """
    if pipeline.context is not None:
        return pipeline.context
    sessions = pipeline.sessions
    adapter = sessions.adapter("web") if sessions is not None else None
    return getattr(adapter, "context", None)


async def run(
    workflow_path: str | None = None,
    task: str | None = None,
    headless: bool = True,
    allure_serve: bool = False,
    record_video: bool = False,
    variables: dict | None = None,
    resolver=None,
    max_heal_attempts: int = 0,
    shadow: bool = False,
    ci: bool = False,
    ci_output: str | None = None,
    observers=None,
    use_heal_cache: bool = True,
    screenshots: str = "every",
    slow_mo_ms: int | None = None,
    approved=None,
):
    """
    Plan, assemble and execute one run — the whole pipeline end to end.

    Opens this run's session and closes it. Which session that is comes from
    the domain named on the RunConfig; for every shipped site that is "web",
    and opening it is what launches the browser. Callers needing finer control
    — a shared session, step-event streaming, validation without opening
    anything — use the pieces directly:

        steps    = validate_plan(cfg)               # opens nothing at all
        prepared = prepare_run(cfg)
        sessions = build_session_set(prepared)
        pipeline = await build_pipeline(prepared, sessions, observers=[my_observer])
        try:
            results = await execute_pipeline(pipeline)
        finally:
            await close_run(prepared, sessions)
    """
    cfg = RunConfig(
        workflow_path=workflow_path,
        task=task,
        headless=headless,
        allure_serve=allure_serve,
        record_video=record_video,
        variables=variables,
        max_heal_attempts=max_heal_attempts,
        use_heal_cache=use_heal_cache,
        shadow=shadow,
        ci=ci,
        ci_output=ci_output,
        screenshots=screenshots,
        slow_mo_ms=slow_mo_ms,
        approved=approved,
    )

    with _run_form_scope():
        # Plan and validate before anything expensive is opened.
        prepared = prepare_run(cfg, resolver=resolver)
        sessions = build_session_set(prepared)
        async with _logged_run(prepared, sessions):
            pipeline = await build_pipeline(prepared, sessions, observers=observers)
            results = await execute_pipeline(pipeline)

        if cfg.allure_serve:
            serve_allure(_stepper_root)
        return results


@contextmanager
def _run_form_scope():
    """Retain values in the enclosing scope for CLI errors and aggregate CI output."""
    outer = current_values()
    values: set[str] = set()
    try:
        with form_scope(values):
            yield
    finally:
        if outer is not None:
            outer.update(values)


def _domain_hooks(name: str, screenshots_dir, screenshots: str) -> list:
    """
    One domain's hooks. The screenshot policy is passed only when it is not
    the default, so a domain registered with the older one-argument hooks
    function keeps working for every run that does not ask for it.
    """
    hooks = get_domain(name).hooks
    if screenshots == "every":
        return hooks(screenshots_dir)
    return hooks(screenshots_dir, screenshots=screenshots)


def run_options(cfg: RunConfig, settings) -> dict:
    """
    The settings this run took effect with, as the Run page shows them:
    metadata.json's `run_options`. Viewport is what the session reads
    (STEPPER_VIEWPORT, which `run --viewport` sets), "" when it is the default.
    """
    import os
    return {
        "show": not cfg.headless,
        "viewport": os.environ.get("STEPPER_VIEWPORT", ""),
        "heal": cfg.max_heal_attempts,
        "heal_cache": cfg.use_heal_cache,
        "video": cfg.record_video,
        "slow_mo_ms": cfg.slow_mo_ms if cfg.slow_mo_ms is not None
                      else getattr(settings, "slow_mo", 0),
        "screenshots": cfg.screenshots,
    }


#: A run's report directory: <date>_<time>_<run label>_<run number>.
_REPORT_DIR = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_(?P<label>.+)_\d{3}$")


def _report_label(name: str) -> str:
    """The run label as RunReportManager writes it into a directory name."""
    return name.lower().replace(" ", "_").replace("/", "_")


def find_heal_suggestions(workflow_path: Path, reports_dir: Path) -> Path | None:
    """
    The newest non-empty heal_suggestions.json written by a run of *this* workflow.

    It used to take the newest one under reports/ whatever workflow wrote it,
    so `heal apply sd_heal_test` after a healed `ol_smoke_test` run read
    OpenLibrary's suggestions and patched any step whose description matched.
    Report directories are named after the workflow, so the label is matched
    exactly — `heal_test` must not pick up `sd_heal_test`'s runs.
    """
    label = _report_label(workflow_path.stem)
    report_candidates = sorted(
        (p for p in reports_dir.glob("*/heal_suggestions.json")
         if (m := _REPORT_DIR.match(p.parent.name)) and m["label"] == label),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    ) if reports_dir.exists() else []

    legacy_candidates = [
        workflow_path.parent.parent / "artifacts" / "heal_suggestions.json",
        workflow_path.parent / "artifacts" / "heal_suggestions.json",
    ]

    for p in report_candidates + legacy_candidates:
        if p.exists() and p.stat().st_size > 2:  # skip empty "[]" files
            return p
    return None


def _steps_for(suggestion: dict, steps: list[dict]) -> list[dict]:
    """
    The workflow steps a suggestion is about.

    Matched on description, and also on action and the original element when
    the suggestion records them: two steps may share a description ("Click
    Login" on two pages) while only one of them was healed, and the other's
    working element must not be overwritten with a cfg found for a different
    page.
    """
    desc     = suggestion.get("description", "")
    action   = suggestion.get("action")
    original = suggestion.get("original")
    return [
        s for s in steps
        if s.get("description") == desc
        and (action is None or s.get("action") == action)
        and (original is None or s.get("element") == original)
    ]


def apply_heals(workflow_path: Path, auto_yes: bool) -> int:
    """
    Read this workflow's heal_suggestions.json, show the diff, and optionally
    patch the workflow JSON. Returns the exit code: 1 when there was nothing
    to read, 0 otherwise (including a user who answers no).
    """
    reports_dir = _stepper_root / "reports"

    suggestions_path = find_heal_suggestions(workflow_path, reports_dir)
    if suggestions_path is None:
        print(f"ERROR: no heal_suggestions.json from a run of {workflow_path.stem} "
              f"found in reports/ or artifacts/.")
        return 1

    print(f"Using heal suggestions from: {suggestions_path}")

    suggestions: list[dict] = json.loads(suggestions_path.read_text(encoding="utf-8"))
    if not suggestions:
        print("Nothing to apply.")
        return 0

    raw = json.loads(workflow_path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        steps = raw
    else:
        steps = raw.get("steps", [])

    patches: list[tuple[dict, dict, dict]] = []  # (step, original, healed)
    for suggestion in suggestions:
        desc     = suggestion.get("description", "")
        original = suggestion.get("original", {})
        healed   = suggestion.get("healed", {})
        matches  = _steps_for(suggestion, steps)
        if not matches:
            print(f"WARNING: no step matches '{desc}' with that action and element "
                  f"— skipping (already applied, or edited since the run)")
            continue
        if len(matches) > 1:
            print(f"WARNING: {len(matches)} steps match '{desc}' with the same "
                  f"element — patching all")
        for s in matches:
            patches.append((s, original, healed))

    if not patches:
        print("Nothing to apply.")
        return 0

    for i, (s, original, healed) in enumerate(patches, 1):
        print(f"Step {i} \"{s.get('description', '')}\":")
        print(f"  BEFORE: {json.dumps(original)}")
        print(f"  AFTER:  {json.dumps(healed)}")

    if not auto_yes:
        answer = input(f"Apply {len(patches)} heal(s) to {workflow_path}? [Y/n]: ").strip().lower()
        if answer == "n":
            print("Aborted.")
            return 0

    for step, _original, healed in patches:
        step["element"] = healed

    updated = raw if isinstance(raw, list) else {**raw, "steps": steps}
    workflow_path.write_text(json.dumps(updated, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"{len(patches)} heal(s) applied to {workflow_path}. Commit to make permanent.")
    return 0


async def run_data_rows(cfg: RunConfig, rows: list[dict], cli_vars: dict) -> list:
    """
    Run one workflow once per data row, reusing whatever the domain can share.

    Each row gets its own session and its own report directory; the shared
    resource and the resolver are built once for the whole set. For the web
    domain "shared" is one browser, so a hundred rows cost one launch and a
    hundred contexts — which is what this function existed to do.

    Returns every row's step results, concatenated, so the caller can derive an
    exit code. It used to return None and the CLI exited 0 whatever the rows did.
    """
    with _run_form_scope():
        runs = await _run_matrix(cfg, rows, cli_vars, [(None, None)])
        return [r for run in runs for r in run.results]


@dataclass(frozen=True)
class SizeRun:
    """One run of a flow at one screen size, and where its report is."""

    name: str | None
    size: Any
    results: list
    report_dir: Path | None = None

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status == "failed")


async def run_viewports(cfg: RunConfig, sizes: list, rows: list[dict] | None = None,
                        cli_vars: dict | None = None) -> list[SizeRun]:
    """
    Run one workflow once per screen size (and per data row, when given).

    `sizes` is what viewport.parse_viewports returns. Each size gets its own
    browser context, not a resized page: touch and the mobile viewport are
    fixed when a context opens. A size that fails does not stop the next one,
    so one command shows all of them. The flow really runs once per size: one
    that places an order places one each time.

    Each run also gets a `screen_size` variable with the size's name.
    """
    with _run_form_scope():
        return await _run_matrix(cfg, rows if rows is not None else [{}], cli_vars or {}, sizes)


def _refuse_sizes_without_a_browser(cfg: RunConfig, steps) -> None:
    """Sizes a run cannot apply would give the same result N times and call it a check."""
    from stepper.domains.web.launch import ELECTRON_PORT_VAR
    if "web" not in plan_domains(cfg, steps, _catalog_registry()):
        raise DomainNotReadyError(
            f"--viewports needs a flow that opens a browser; {cfg.run_label} does not", {})
    if os.environ.get(ELECTRON_PORT_VAR, "").strip():
        raise DomainNotReadyError(
            f"--viewports cannot resize a running Electron app; unset {ELECTRON_PORT_VAR}", {})


async def _run_matrix(cfg: RunConfig, rows: list[dict], cli_vars: dict, sizes: list) -> list[SizeRun]:
    """Every row at every size, on one shared resource. A size of None is the default window."""
    from stepper.domains.web.viewport import SIZE_GROUP_VAR, viewport_scope

    settings = build_settings(cfg)
    resolver = build_resolver(settings.use_visual_ai)
    # Domains register themselves from each folder's register(), which
    # prepare_run reaches only inside the loop. Asked for before that, every
    # domain but web was unknown: `run db_smoke --data rows.json` failed with
    # "Unknown domain: 'db'".
    register_domains()
    # The shared resource belongs to the primary domain, which the steps name.
    sized = any(size is not None for _, size in sizes)
    named = {"screen_size": sizes[0][0]} if sized else {}
    first = replace(cfg, variables={**named, **rows[0], **cli_vars}) if rows else cfg
    steps    = plan_steps(first)
    if sized:
        _refuse_sizes_without_a_browser(cfg, steps)
    cfg      = replace(cfg, domain=primary_domain(cfg, steps, _catalog_registry()))
    domain   = get_domain(cfg.domain)
    runs: list[SizeRun] = []
    duration_s = 0.0
    drift_score = None
    group = os.environ.get(SIZE_GROUP_VAR, "").strip() or uuid.uuid4().hex

    async with domain.shared(cfg, settings) as shared:
        for (name, size), (i, row) in product(sizes, enumerate(rows, 1)):
            merged = {**row, **cli_vars}
            if sized:
                # Lets a flow keep one baseline per size: "home-{{screen_size}}".
                merged = {"screen_size": name, **merged}
                logger.info("[screen size] %s (%s), row %s/%s", name, size, i, len(rows))
            else:
                logger.info("[data-driven] row %s/%s", i, len(rows))

            with viewport_scope(size), _run_form_scope():
                row_cfg  = replace(cfg, variables=merged, allure_serve=False)
                prepared = prepare_run(row_cfg, resolver=resolver)
                if sized and prepared.test_reporter is not None:
                    prepared.test_reporter.size_run = {"group": group, "size": name, "row": i}
                sessions = build_session_set(prepared, shared=shared)
                async with _logged_run(prepared, sessions):
                    pipeline = await build_pipeline(prepared, sessions)
                    results, row_duration_s, drift_score = await _execute_pipeline(pipeline, data_row=True)
                    reporter = prepared.test_reporter
                    runs.append(SizeRun(name, size, results,
                                        reporter.manager.current_test_dir if reporter else None))
                    duration_s += row_duration_s

    if cfg.ci:
        _write_ci_summary(cfg, [r for run in runs for r in run.results], drift_score, duration_s,
                          size_runs=runs if sized else None)
    return runs
