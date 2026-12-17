"""
runner/step_runner.py — Orchestrates step execution.

Pattern: Observer (notifies UI, logger, reporter on each step event)
SRP:  Only responsible for the execution loop. Does NOT know about:
      - how elements are found (→ ElementResolver)
      - what each action does (→ ActionStrategy)
      - how results are reported (→ ReporterStrategy)
      - UI updates (→ StepObserver)

DIP: Depends on interfaces, not concrete classes.
"""

from __future__ import annotations
import asyncio
import logging
import time
from pathlib import Path

import dataclasses

from stepper.engine.interfaces import (
    StepConfig, StepResult, StepObserver,
    ActionFactory, ReporterStrategy, ExecutionContext
)
from stepper.engine.runner.interpolation import (context_lookup, has_reference, is_item_binding,
                                                 resolve, unresolved_message)
from stepper.engine.runner.when_eval import ConditionRegistry, core_conditions, guard_result
from stepper.engine.runner.hooks import StepHook
from stepper.engine.reporter.redact import (
    form_context_scope, redact_output, redact_text, register_form_fields,
)
from stepper.engine.reporter.run_report_reporter import step_snapshot
from stepper.engine.resolvers.null_resolver import NullResolver
from stepper.engine.session import SessionSet
from stepper.engine.browser.human_behaviour import HumanBehaviour
from stepper.engine.healer.interfaces import FREE_TIER, HealerStrategy
from stepper.engine.healer.dom_snapshot import DOMSnapshotCascade
from stepper.engine.healer.annotator import HealAnnotator
from stepper.engine.healer.visual_bridge import VisualBridge
from stepper.engine.healer.heal_cache import HealCache
from poms.shared.diagnostics import log_swallowed

logger = logging.getLogger(__name__)


async def _run_heal_assert(page, spec: dict) -> bool:
    """Return True if all assertions in spec pass, False otherwise."""
    try:
        if "url_contains" in spec:
            if spec["url_contains"] not in page.url:
                return False
        if "url_not_contains" in spec:
            if spec["url_not_contains"] in page.url:
                return False
        if "element_visible" in spec:
            if not await page.locator(spec["element_visible"]).is_visible():
                return False
        if "element_text_contains" in spec:
            sel  = spec["element_text_contains"]["selector"]
            text = spec["element_text_contains"]["text"]
            if text not in await page.locator(sel).inner_text():
                return False
        return True
    except Exception:
        return False


def _heal_succeeded(rep_results: list) -> bool:
    """
    True only when every replacement step actually ran and passed.

    This used to be `all(r.status != "failed")`. "skipped" is not "failed", so a
    replacement whose element was *still* not found counted as a successful
    heal: the step was recorded as healed, the run reported 0 failed, and the
    thing the heal existed to fix had not happened. A heal that resolves nothing
    is a heal that did not work.

    An empty result list is not success either — nothing ran, so nothing healed.
    """
    return bool(rep_results) and all(
        r.status in ("passed", "healed") for r in rep_results
    )


async def _heal_assert_passed(page, step) -> bool:
    """A step with no heal_assert passes vacuously; one with it must satisfy it."""
    if not step.heal_assert:
        return True
    return await _run_heal_assert(page, step.heal_assert)


class StepRunner:
    """
    Iterates over a list of StepConfig, dispatches each to the correct
    ActionStrategy via ActionFactory, and notifies all registered observers.
    """

    def __init__(
        self,
        page=None,
        action_factory: ActionFactory | None = None,
        reporter: ReporterStrategy | None = None,
        resolver=None,
        screenshots_dir: Path | None = None,
        behaviour: HumanBehaviour | None = None,
        healer: HealerStrategy | None = None,
        max_heal_attempts: int = 0,
        cache: HealCache | None = None,
        hooks: dict[str | None, list[StepHook]] | None = None,
        session=None,
        sessions: SessionSet | None = None,
        conditions: ConditionRegistry | None = None,
        strict_heal_order: bool = False,
    ):
        """
        page / session / sessions
            What actions act on. `sessions` is a SessionSet — domain -> session,
            opened on first use — and per step the runner asks the action which
            domain it needs and looks that up. `page` and `session` remain: one
            already-open object, wrapped in a set that answers every domain with
            it, which is exactly how this loop behaved before routing existed.
            `_page` still reads back the primary session.

        resolver
            Optional. A domain with no elements to find passes nothing and gets
            a NullResolver: descriptions go nowhere, and an action that tries to
            resolve one raises NoResolverError naming what it wanted. It used to
            be a required ElementResolver | ShadowRunner, which is why a
            non-browser run failed every step with an AttributeError.

        hooks
            Per-step hooks, keyed by domain: {"web": [...], "db": [...]}. A
            step runs its own domain's hooks and no others — which is what
            keeps a browser's screenshot hook away from a database connection.
            None is a key like any other, so hooks for session-agnostic steps
            go under {None: [...]}; nothing in the tree wants any.

            Empty by default. The runner brings no domain behaviour of its own;
            the web domain supplies its CAPTCHA probe and auto-screenshot
            through domains/web/session.py.

        conditions
            The `when` vocabulary this run understands. Core predicates only by
            default; the web domain adds url_contains and element_exists
            through the same route as its hooks. An unregistered condition
            raises rather than quietly running the step it was meant to guard.

        strict_heal_order
            Off by default, which keeps the heal loop as it always was. On, each
            step's healing climbs the healer's rungs in order (a free
            embed_direct try, then the cheap tier twice, then the big model): the
            loop passes the failed rungs as `tried`, recaptures the page without
            the embed_direct shortcut once it has been tried, does not count the
            free try against max_heal_attempts, and records the rung that healed
            in healed_element["tier"]. Only the BrightSky executors turn it on.
        """
        if action_factory is None:
            raise TypeError("StepRunner requires action_factory=")
        if reporter is None:
            raise TypeError("StepRunner requires reporter=")

        self._sessions        = sessions if sessions is not None else SessionSet.single(
            page if page is not None else session
        )
        self._factory         = action_factory
        self._resolver        = resolver if resolver is not None else NullResolver()
        self._reporter        = reporter
        self._behaviour       = behaviour or HumanBehaviour()
        self._healer          = healer
        self._max_heal_attempts = min(max_heal_attempts, 3)  # hard cap
        self._cache           = cache
        self._strict_heal_order = strict_heal_order
        self._observers: list[StepObserver] = []
        if screenshots_dir is not None:
            self._screenshots_dir: Path | None = Path(screenshots_dir)
        else:
            self._screenshots_dir = None
        self._hooks: dict[str | None, list[StepHook]] = {
            domain: list(items) for domain, items in (hooks or {}).items()
        }
        self._conditions = conditions if conditions is not None else core_conditions()

    def _hooks_for(self, step: StepConfig) -> list[StepHook]:
        """
        The hooks for this step's domain, and only those.

        Resolved from the action rather than the step, because the action is
        what declares a domain. An unknown action has no hooks — it is about to
        fail in the retry loop with a better message than a hook could give.
        """
        try:
            domain = self._factory.create(step.action).domain
        except Exception:
            return []
        return self._hooks.get(domain, ())

    async def _session_for(self, step: StepConfig):
        """
        The session this step's action acts on, opened if this is its first use.

        Hooks and the heal loop used to read the run's *primary* session, so in
        a run whose primary was http or db a web step's screenshot hook and DOM
        snapshot were handed an HTTP client or a database connection — and the
        error was swallowed. Falls back to the primary only when the action
        cannot be resolved or its session cannot open; the retry loop is about
        to report that with a better message.
        """
        try:
            domain = self._factory.create(step.action).domain
        except Exception:
            return self._page
        if domain is None:
            return self._page
        try:
            return await self._sessions.get(domain)
        except Exception as _e:
            log_swallowed(f"StepRunner._session_for[{step.action}]", _e, logger)
            return self._page

    @property
    def _page(self):
        """
        The run's primary session.

        Read by the heal loop's DOM snapshots and by the `when` evaluator, both
        of which are web-only and move behind the domain in M3/M4. A property
        rather than a field so it stays correct when the primary opens after
        the runner is built.
        """
        return self._sessions.primary

    def add_observer(self, observer: StepObserver):
        self._observers.append(observer)
        return self

    def add_hook(self, domain: str | None, hook: StepHook) -> "StepRunner":
        """
        Attach one more hook for `domain`, after any it was built with.

        Replacement runners in the heal loop are built with hooks=self._hooks,
        so they run it too: a heal whose replacement misses a hook's check is
        not a heal.
        """
        self._hooks.setdefault(domain, []).append(hook)
        return self

    async def run(self, steps: list[StepConfig],
                  context: ExecutionContext | None = None) -> tuple[list[StepResult], ExecutionContext]:
        ctx = context if context is not None else ExecutionContext()
        with form_context_scope([step_snapshot(step) for step in steps], ctx):
            return await self._run_steps(steps, ctx)

    async def _run_steps(self, steps: list[StepConfig], ctx: ExecutionContext
                         ) -> tuple[list[StepResult], ExecutionContext]:
        results = []
        heal_suggestions: list[dict] = []

        for idx, step in enumerate(steps):
            # Resolve {{name}} against the context before anything reads the
            # step. Plan-time substitution covered the variables{} block; this
            # covers whatever an earlier step stored.
            #
            # It has to happen here rather than inside _run_step: `when` is
            # evaluated below, and the observers fire above it, so resolving
            # later would leave a condition comparing against the literal
            # "{{v}}" and a log line printing a token the report does not have.
            #
            # A name the context cannot answer stops the step. Dispatching it
            # would pass "{{item}}" into an action as an argument, and the
            # failure that follows names neither the step nor the reference.
            step, missing = _resolve_context_vars(step, ctx)
            register_form_fields(step_snapshot(step))
            if missing:
                error  = _unresolved_error(missing, ctx)
                result = StepResult(step=step, status="failed", error=error)
                self._notify_start(idx, step)
                self._notify_log(f"✗ Step {idx+1} — {error}", "error")
                self._reporter.record_step(result)
                self._notify_done(idx, result)
                results.append(result)
                if step.continue_on_failure:
                    continue
                self._notify_log(f"✗ Hard stop at step {idx+1}: {error}", "error")
                break

            self._notify_start(idx, step)

            result = await guard_result(step, ctx, self._sessions, self._conditions)
            if result is None:
                result, step_suggestions, ctx = await self._run_step(idx, step, steps, ctx)
                heal_suggestions.extend(step_suggestions)
            elif result.status == "failed":
                logger.error("Step %d %s", idx + 1, result.error)

            self._reporter.record_step(result)
            self._notify_done(idx, result)
            results.append(result)

            # Hard stop on failure — unless step opts out with continue_on_failure
            if result.status == "failed":
                if step.continue_on_failure:
                    self._notify_log(
                        f"⚠ Step {idx+1} failed but continue_on_failure=true — proceeding",
                        "warning",
                    )
                else:
                    self._notify_log(f"✗ Hard stop at step {idx+1}: {result.error}", "error")
                    break

        if heal_suggestions and self._screenshots_dir:
            import json as _json
            suggestions_path = self._screenshots_dir.parent / "heal_suggestions.json"
            try:
                suggestions_path.write_text(
                    _json.dumps(redact_output(heal_suggestions), indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                logger.info(f"[StepRunner] heal suggestions → {suggestions_path}")
            except Exception as _e:
                log_swallowed("StepRunner.run[heal_suggestions write]", _e, logger)

        return results, ctx

    async def _run_step(
        self, idx: int, step: StepConfig, steps: list[StepConfig], ctx: ExecutionContext
    ) -> tuple[StepResult, list[dict], ExecutionContext]:
        # {{name}} was resolved in run(), before `when` was evaluated and
        # before the observers saw the step. Sub-runners that call _run_step
        # directly go through run() too, so there is no second path in.

        # Pre-step hooks — this step's domain only. Any may abort the step by
        # returning a result; the web domain's CaptchaHook is the one that does.
        # A hook that raises is logged and ignored: a broken hook must not take
        # the run down.
        hooks = self._hooks_for(step)
        target = await self._session_for(step) if hooks else None
        for hook in hooks:
            try:
                aborted = await hook.before(target, step, idx)
            except Exception as _e:
                log_swallowed(f"StepRunner[{type(hook).__name__}.before, step {idx+1}]",
                              _e, logger)
                continue
            if aborted is not None:
                self._notify_log(
                    f"✗ Step {idx+1} stopped before it ran — {aborted.error}", "error"
                )
                return aborted, [], ctx

        # Inter-step human-like pause (jittered)
        await self._behaviour.inter_step_delay()

        result = await self._run_retry_loop(idx, step, ctx)

        # Healing loop — fires when: step failed or skipped (element not found),
        # healer injected, step hasn't opted out with heal=False, attempts remain.
        # Note: when-condition skips never reach here (they use `continue` above).
        step_suggestions: list[dict] = []
        if (
            result.status in ("failed", "skipped")
            and self._healer is not None
            and step.heal is not False
            and self._max_heal_attempts > 0
        ):
            result, step_suggestions, ctx = await self._run_heal_loop(idx, step, steps, result, ctx)

        # Post-step hooks. They see the final result — after retries and after
        # the heal loop — and may amend it; ScreenshotHook attaches its path here.
        for hook in hooks:
            try:
                await hook.after(target, step, result, idx)
            except Exception as _e:
                log_swallowed(f"StepRunner[{type(hook).__name__}.after, step {idx+1}]",
                              _e, logger)

        return result, step_suggestions, ctx

    async def _run_retry_loop(
        self, idx: int, step: StepConfig, ctx: ExecutionContext
    ) -> StepResult:
        t0 = time.monotonic()
        max_attempts = 1 + max(0, step.retry)
        result: StepResult = StepResult(step=step, status="failed", error="no attempts made")
        domain: str | None = None
        for attempt in range(max_attempts):
            try:
                action = self._factory.create(step.action)
                # The action names its domain; the set hands back that domain's
                # session, opening it if this is the first step to need it.
                domain = action.domain
                target = await self._sessions.get(domain)
                self._resolver.set_context_description(step.description)
                result = await action.execute(target, step, self._resolver, ctx, self._behaviour)
            except Exception as e:
                logger.error(f"Step {idx+1} raised: {e}")
                result = StepResult(step=step, status="failed", error=str(e))

            if result.status != "failed" or attempt == max_attempts - 1:
                break

            delay_s = step.retry_delay_ms / 1000
            logger.warning(
                f"Step {idx+1} failed (attempt {attempt+1}/{max_attempts}) "
                f"— retrying in {step.retry_delay_ms}ms"
            )
            await asyncio.sleep(delay_s)

        result.duration_ms = round((time.monotonic() - t0) * 1000, 1)
        result.domain = domain
        return result

    async def _run_heal_loop(
        self, idx: int, step: StepConfig, steps: list[StepConfig],
        result: StepResult, ctx: ExecutionContext
    ) -> tuple[StepResult, list[dict], ExecutionContext]:
        new_suggestions: list[dict] = []
        # The step's own session — a run whose first step was http or db still
        # heals a web step against the browser, not against that client.
        page = await self._session_for(step)
        strict = self._strict_heal_order
        heal_attempt = 0      # every iteration, what StepResult.heal_attempts reports
        counted = 0           # iterations that use up one of max_heal_attempts
        free_used = False     # strict: the first FREE_TIER try is not counted
        tried: list[str] = [] # strict: rungs tried for this step that did not heal
        while counted < self._max_heal_attempts:
            heal_attempt += 1
            counted += 1
            tier: str | None = None
            self._notify_log(
                f"⚕ Healing step {idx+1} (attempt {heal_attempt}/{self._max_heal_attempts})",
                "warning",
            )
            try:
                cached_cfg: dict | None = None
                if self._cache:
                    cached_cfg = self._cache.get(step)
                if self._cache and cached_cfg is not None:
                    self._notify_log(
                        f"⚕ [HealCache] HIT for '{step.action}' — skipping cascade", "warning"
                    )
                    healed_step = dataclasses.replace(step, element=cached_cfg)
                    replacement_steps = [healed_step]
                    rep_results, ctx = await self._sub_runner().run(replacement_steps, ctx)
                    # heal_assert is checked here too. It used to be applied only
                    # on the cascade path, so a cached cfg that no longer
                    # resolved skipped the one guard written to catch exactly
                    # that — and reported the step healed anyway.
                    if _heal_succeeded(rep_results) and await _heal_assert_passed(
                        page, step
                    ):
                        healed_confidence = rep_results[0].confidence if rep_results else 0.0
                        result = dataclasses.replace(
                            result, status="healed", error="",
                            confidence=healed_confidence,
                            heal_attempts=heal_attempt,
                            healed_element={"original": step.element, "healed": cached_cfg,
                                            **({"tier": "heal_cache"} if strict else {})},
                        )
                        new_suggestions.append({
                            "step": idx + 1,
                            "description": step.description,
                            "action": step.action,
                            "original": step.element,
                            "healed": cached_cfg,
                        })
                        break
                    else:
                        logger.warning(
                            f"[HealCache] stale entry for '{step.action}' — falling through to cascade"
                        )

                bridge_result = await VisualBridge.check(page, step)
                if bridge_result == "hidden":
                    self._notify_log(
                        "⚕ Visual bridge: element hidden — injecting scroll_to step", "warning"
                    )
                    inject_result = await self._try_inject_pre_step("scroll_to", step, ctx)
                    if inject_result is not None:
                        orig_result, ctx = inject_result
                        if await self._injection_healed(orig_result, step, page):
                            result = self._healed_by_injection(result, orig_result, heal_attempt)
                            self._notify_log(
                                f"⚕ Step {idx+1} healed via scroll_to injection", "warning"
                            )
                            break
                    self._notify_log(
                        "⚕ scroll_to injection did not fix step — proceeding to cascade", "warning"
                    )
                elif bridge_result == "disabled":
                    self._notify_log(
                        "⚕ Visual bridge: element disabled — injecting wait step", "warning"
                    )
                    inject_result = await self._try_inject_pre_step("wait", step, ctx)
                    if inject_result is not None:
                        orig_result, ctx = inject_result
                        if await self._injection_healed(orig_result, step, page):
                            result = self._healed_by_injection(result, orig_result, heal_attempt)
                            self._notify_log(
                                f"⚕ Step {idx+1} healed via wait injection", "warning"
                            )
                            break
                    result = dataclasses.replace(result, status="failed",
                        error="element found but disabled — wait injection also failed")
                    self._notify_log(
                        "⚕ Visual bridge: element disabled — wait injection failed", "warning"
                    )
                    break

                if not strict:
                    dom = await DOMSnapshotCascade.capture(page, step)
                    assert self._healer is not None
                    replacement_steps = await self._healer.heal(
                        step, result.error, dom,
                        all_steps=steps,
                        current_index=idx,
                        context_vars=dict(ctx.counts) if ctx.counts else None,
                    )
                else:
                    if FREE_TIER in tried:
                        dom = await DOMSnapshotCascade.capture(
                            page, step, skip_direct=True
                        )
                    else:
                        dom = await DOMSnapshotCascade.capture(page, step)
                    assert self._healer is not None
                    tier = self._healer.tier_for(dom, tuple(tried))
                    if tier == FREE_TIER and not free_used:
                        free_used = True
                        counted -= 1
                    replacement_steps = await self._healer.heal(
                        step, result.error, dom,
                        all_steps=steps,
                        current_index=idx,
                        context_vars=dict(ctx.counts) if ctx.counts else None,
                        tried=tuple(tried),
                    )

                rep_results, ctx = await self._sub_runner().run(replacement_steps, ctx)

                if _heal_succeeded(rep_results):
                    # Optional post-heal assertion
                    if step.heal_assert and not await _run_heal_assert(
                        page, step.heal_assert
                    ):
                        self._notify_log(
                            f"⚕ Heal attempt {heal_attempt} ran but assertion failed — retrying",
                            "warning",
                        )
                        if tier is not None:
                            tried.append(tier)
                        continue

                    healed_cfg = replacement_steps[0].element if replacement_steps else {}
                    healed_confidence = rep_results[0].confidence if rep_results else 0.0
                    annotated_path = None
                    if self._screenshots_dir and healed_cfg:
                        annotated_path = await HealAnnotator.capture(
                            page, healed_cfg,
                            idx + 1, "healed",
                            self._screenshots_dir,
                        )
                    result = dataclasses.replace(
                        result,
                        status="healed",
                        error="",
                        confidence=healed_confidence,
                        heal_attempts=heal_attempt,
                        healed_element={
                            "original": step.element,
                            "healed":   healed_cfg,
                            "annotated_screenshot": annotated_path,
                            **({"tier": tier} if strict else {}),
                        },
                    )
                    new_suggestions.append({
                        "step":     idx + 1,
                        "description": step.description,
                        "action":   step.action,
                        "original": step.element,
                        "healed":   healed_cfg,
                        "annotated_screenshot": annotated_path,
                    })
                    if self._cache and healed_cfg:
                        self._cache.put(step, healed_cfg)
                    self._notify_log(
                        f"⚕ Step {idx+1} healed on attempt {heal_attempt}", "warning"
                    )
                    break

                if tier is not None:
                    tried.append(tier)

            except Exception as heal_exc:
                logger.warning(f"[StepRunner] heal attempt {heal_attempt} failed: {heal_exc}")
                if tier is not None:
                    tried.append(tier)

        return result, new_suggestions, ctx

    async def _injection_healed(self, rerun: StepResult, step: StepConfig, page) -> bool:
        """
        Whether a re-run after an injected scroll_to / wait really healed the step.

        The same two tests the cache and cascade paths apply. This path used to
        accept any status but "failed", so a re-run whose element was still not
        found ("skipped") counted as healed, and it never read `heal_assert` —
        the one guard a workflow writes to say what a real heal looks like.
        """
        return _heal_succeeded([rerun]) and await _heal_assert_passed(page, step)

    @staticmethod
    def _healed_by_injection(result: StepResult, rerun: StepResult,
                             heal_attempt: int) -> StepResult:
        return dataclasses.replace(result, status="healed", error="",
                                   confidence=rerun.confidence,
                                   heal_attempts=heal_attempt)

    def _sub_runner(self) -> StepRunner:
        """
        A runner for the steps the heal loop runs on this runner's behalf: a
        cached cfg, the healer's replacements, an injected scroll_to / wait.

        It shares everything — sessions, actions, resolver, reporter, hooks,
        conditions, observers — except the healer, which it never has: a
        replacement that fails must not start healing itself.
        """
        runner = StepRunner(
            sessions=self._sessions,
            action_factory=self._factory,
            resolver=self._resolver,
            reporter=self._reporter,
            screenshots_dir=self._screenshots_dir,
            behaviour=self._behaviour,
            healer=None,
            hooks=self._hooks,
            conditions=self._conditions,
        )
        for obs in self._observers:
            runner.add_observer(obs)
        return runner

    async def _try_inject_pre_step(
        self, pre_action: str, step: StepConfig, ctx: ExecutionContext
    ) -> tuple[StepResult, ExecutionContext] | None:
        """Run a safe pre-step (scroll_to / wait) then re-run the original step.

        The pre-step uses continue_on_failure=True so the original step always runs
        regardless of whether the pre-step succeeded — the caller inspects the
        original step's result to decide if injection fixed the problem.
        Returns (original_step_result, ctx) or None on unexpected exception.
        """
        try:
            pre_step = StepConfig(
                action=pre_action,
                description=f"{pre_action}: {step.description}",
                element=step.element,
                continue_on_failure=True,
            )
            rep_results, ctx = await self._sub_runner().run([pre_step, step], ctx)
            return rep_results[-1], ctx
        except Exception as e:
            logger.warning(f"[StepRunner] pre-step injection ({pre_action}) failed: {e}")
            return None

    # ── Observer notifications ─────────────────────────────────────────────────

    def _notify(self, method: str, *args):
        for obs in self._observers:
            try:
                getattr(obs, method)(*args)
            except Exception as exc:
                logger.debug("Observer callback %s failed (%s)", method, type(exc).__name__)

    def _notify_start(self, idx: int, step: StepConfig):
        self._notify("on_step_start", idx, step)

    def _notify_done(self, idx: int, result: StepResult):
        self._notify("on_step_done", idx, result)

    def _notify_log(self, msg: str, level: str = "info"):
        self._notify("on_log", redact_text(msg), level)


# ── Runtime context variable resolution ──────────────────────────────────────

#: Step fields a `{{name}}` may appear in. Everything a workflow author writes
#: as data, which is every field except the engine's own controls (retry,
#: heal, continue_on_failure and the rest are numbers and booleans from JSON,
#: never templates).
#:
#: `when` is included so a condition can compare against a stored value —
#: {"context_equals": {"key": "count", "value": "{{target}}"}} — which is
#: otherwise impossible. Conditions read the context directly for their *keys*;
#: this is about their operands.
_TEMPLATED_FIELDS = ("url", "input_value", "element", "extra", "when", "description")


def _resolve_context_vars(
    step: StepConfig, ctx: ExecutionContext
) -> tuple[StepConfig, list[str]]:
    """
    Substitute `{{name}}` in a step from the run's ExecutionContext.

    Returns `(step, missing)`. The step is a new StepConfig when anything
    changed and the original otherwise — callers may run the same StepConfig
    more than once (run_data_rows repeats a workflow per row), so mutating it
    would bake the first pass's values into every later one.

    `missing` names every reference the context could not answer. The caller
    fails the step rather than dispatching it: see runner/interpolation.py for
    why this pass is strict where the other two are forgiving.
    """
    lookup = context_lookup(ctx)
    changed: dict = {}
    missing: list[str] = []

    for field in _TEMPLATED_FIELDS:
        original = getattr(step, field, None)
        value = _shield_page_num(original) if field == "extra" else original
        if not has_reference(value):
            continue
        if field == "extra" and step.action == "for_each_item" and "steps" in value:
            # Child item names belong to the loop, even if the parent stored "index".
            def child_lookup(name):
                if is_item_binding(name):
                    return True, "{{" + name + "}}"
                return lookup(name)

            outer = value.copy()
            children = outer.pop("steps")
            resolved, absent = resolve(outer, lookup)
            resolved["steps"], child_missing = resolve(children, child_lookup)
            absent.extend(child_missing)
        else:
            resolved, absent = resolve(value, lookup)
        missing.extend(absent)
        if field == "extra":
            resolved = _unshield_page_num(resolved)
        if resolved != original:
            changed[field] = resolved

    if "when" in changed and changed["when"] is None:
        changed["_explicit_when_null"] = True
    if not changed:
        return step, list(dict.fromkeys(missing))
    return dataclasses.replace(step, **changed), list(dict.fromkeys(missing))


_PAGE_NUM = "{{page_num}}"
_PAGE_NUM_SHIELD = "\x00page_num\x00"


def _shield_page_num(node):
    """Hide paginate's own {{page_num}} in every next_url_pattern, at any depth.

    paginate fills it per page; resolving it from the context failed the step,
    or the for_each_item / parallel step holding it, before anything ran."""
    if isinstance(node, dict):
        return {k: (v.replace(_PAGE_NUM, _PAGE_NUM_SHIELD)
                    if k == "next_url_pattern" and isinstance(v, str) else _shield_page_num(v))
                for k, v in node.items()}
    if isinstance(node, list):
        return [_shield_page_num(v) for v in node]
    return node


def _unshield_page_num(node):
    if isinstance(node, str):
        return node.replace(_PAGE_NUM_SHIELD, _PAGE_NUM)
    if isinstance(node, dict):
        return {k: _unshield_page_num(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_unshield_page_num(v) for v in node]
    return node


def _unresolved_error(missing: list[str], ctx: ExecutionContext) -> str:
    return unresolved_message(
        missing, ctx,
        hint=("A {{name}} left at run time reads a value an earlier step stored; "
              "the workflow's own `variables` are substituted by the planner "
              "before the run instead."),
    )


# ── Built-in Observers ────────────────────────────────────────────────────────

class LoggingObserver(StepObserver):
    """Writes step events to the Python logger."""

    def on_step_start(self, idx: int, step: StepConfig):
        logger.info(f"▶ Step {idx+1}: {step.description or step.action}")

    def on_step_done(self, idx: int, result: StepResult):
        icon = {"passed": "✓", "failed": "✗", "skipped": "○", "warned": "⚠"}.get(
            result.status, "•"
        )
        logger.info(f"{icon} Step {idx+1} → {result.status}")

    def on_log(self, message: str, level: str = "info"):
        getattr(logger, level, logger.info)(message)


class CallbackObserver(StepObserver):
    """
    Bridges the runner to external callbacks (e.g. Tkinter UI, Streamlit).
    Accepts callables so callers don't need to subclass.
    """

    def __init__(
        self,
        on_start=None,
        on_done=None,
        on_log=None,
    ):
        self._on_start = on_start or (lambda *a: None)
        self._on_done  = on_done  or (lambda *a: None)
        self._on_log   = on_log   or (lambda *a: None)

    def on_step_start(self, idx: int, step: StepConfig):
        self._on_start(idx, step)

    def on_step_done(self, idx: int, result: StepResult):
        self._on_done(idx, result)

    def on_log(self, message: str, level: str = "info"):
        self._on_log(message, level)
