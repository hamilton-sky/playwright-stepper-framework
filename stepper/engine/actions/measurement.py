"""
actions/measurement.py — judge the rendered result against a threshold.

measure_performance compares navigation timings against a budget;
visual_compare compares a screenshot against a stored baseline. Both write an
artifact under stepper/artifacts/ and both fail the step on a regression, which
is what separates them from the plain `screenshot` action in basic.py.

assert_layout judges the render too, by measuring the DOM instead of pixels:
see layout_probes.js.
"""

from __future__ import annotations
import json
import logging
from pathlib import Path

from stepper.engine.interfaces import (
    ActionStrategy, StepConfig, StepResult, ExecutionContext,
)
from stepper.engine.params import Param

logger = logging.getLogger(__name__)

# Absolute path to stepper/ — used to resolve relative output paths in workflow
# JSON files so artifacts always land inside stepper/ regardless of cwd.
_stepper_root = Path(__file__).resolve().parent.parent.parent


def _data_root() -> Path:
    """The project folder when there is one, else the package (bootstrap/project.py)."""
    from stepper.bootstrap.project import data_root
    return data_root()


class MeasurePerformanceAction(ActionStrategy):
    """
    Bonus: navigate to URL and measure web performance metrics.
    Writes performance_report.json.
    Exam bonus requirement.
    """
    action_name = "measure_performance"
    fields = ("url", "input_value")
    params = (
        Param("threshold_ms", "number", default=3000, doc="Fail above this load time."),
        Param("output_path", "path", default="artifacts/performance.json",
              doc="Where the measurements are written."),
    )
    example = {"action": "measure_performance", "description": "Home page loads fast",
               "url": "{{base_url}}/", "extra": {"threshold_ms": 3000}}
    domain      = "web"
    read_only   = True

    def __init__(self):
        # Path only — the directory is created when a run actually writes to it.
        # build_default_registry() constructs every action, so a mkdir here made
        # read-only commands like `list` and `actions` create directories.
        # Resolved per run (project folder, else the package), not here.
        self._default_output = Path("artifacts") / "performance.json"

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        url       = step.url or step.input_value
        threshold = step.extra.get("threshold_ms", 3000)

        await page.goto(url, wait_until="networkidle", timeout=30_000)

        metrics = await page.evaluate("""() => {
            const t = performance.timing;
            const p = performance.getEntriesByType('paint');
            return {
                load_time_ms:            t.loadEventEnd - t.navigationStart,
                dom_content_loaded_ms:   t.domContentLoadedEventEnd - t.navigationStart,
                first_paint_ms:          p.find(e => e.name === 'first-paint')?.startTime || null
            };
        }""")

        report = {**metrics, "url": url, "threshold_ms": threshold}

        raw_path = Path(step.extra.get("output_path", "artifacts/performance.json"))
        output_path = raw_path if raw_path.is_absolute() else _data_root() / raw_path
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w") as f:
            json.dump(report, f, indent=2)

        logger.info(f"performance: {metrics} → {output_path}")
        load_time_ms = metrics["load_time_ms"]
        if load_time_ms > threshold:
            reason = f"Performance threshold exceeded: {load_time_ms}ms > {threshold}ms"
            logger.warning(reason)
            return StepResult(step=step, status="failed", error=reason)
        return StepResult(step=step, status="passed")


class VisualCompareAction(ActionStrategy):
    """
    Take a screenshot and compare it against a stored baseline.

    First run (no baseline exists): saves the screenshot as the baseline and
    passes — so the first run always bootstraps the baseline automatically.

    Subsequent runs: pixel-diffs the current screenshot against the baseline.
    If the diff ratio exceeds `threshold` (default 0.01 = 1%), the step fails
    and a diff image is written next to the baseline for review.

    Step config (extra keys):
        snapshot_name  str   Required. Unique name for this comparison point.
                             e.g. "search-results-dune" or "shelf-after-add"
        threshold      float Optional. Max allowed diff ratio (0.0–1.0). Default 0.01.
        full_page      bool  Optional. Full-page screenshot. Default False.
        update         bool  Optional. If true, overwrite baseline with current shot.
                             Use this when an intentional UI change is approved.

    Baselines are stored in:  stepper/artifacts/baselines/<snapshot_name>.png
    Diff images are stored in: stepper/artifacts/baselines/<snapshot_name>.diff.png
    (engine-level; site-specific artifacts live under stepper/sites/<site>/artifacts/)

    JSON example:
        {
            "action": "visual_compare",
            "description": "Shelf state after adding Dune books",
            "extra": {
                "snapshot_name": "shelf-after-dune-add",
                "threshold": 0.02
            }
        }

    To update a baseline after an approved UI change:
        {
            "action": "visual_compare",
            "extra": { "snapshot_name": "shelf-after-dune-add", "update": true }
        }
    """
    action_name = "visual_compare"
    params = (
        Param("snapshot_name", "text", required=True,
              doc="Unique name for this comparison point."),
        Param("threshold", "number", default=0.01, doc="Max allowed diff ratio, 0 to 1."),
        Param("full_page", "bool", default=False, doc="Capture the full page."),
        Param("update", "bool", default=False, doc="Overwrite the baseline."),
    )
    example = {"action": "visual_compare", "description": "Shelf looks the same",
               "extra": {"snapshot_name": "shelf"}}
    domain      = "web"
    read_only   = True

    def __init__(self):
        # Path only; created on first write. See MeasurePerformanceAction.
        self._baselines_dir = None      # resolved per run: _data_root()/artifacts/baselines

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        from PIL import Image, ImageChops, ImageEnhance
        import io
        import numpy as np

        snapshot_name = step.extra.get("snapshot_name")
        if not snapshot_name:
            return StepResult(
                step=step, status="failed",
                error="visual_compare requires extra.snapshot_name"
            )

        threshold  = float(step.extra.get("threshold", 0.01))
        full_page  = bool(step.extra.get("full_page", False))
        do_update  = bool(step.extra.get("update", False))

        if self._baselines_dir is None:
            self._baselines_dir = _data_root() / "artifacts" / "baselines"
        baseline_path = self._baselines_dir / f"{snapshot_name}.png"
        diff_path     = self._baselines_dir / f"{snapshot_name}.diff.png"

        # Capture current state
        raw_bytes = await page.screenshot(full_page=full_page)
        current   = Image.open(io.BytesIO(raw_bytes)).convert("RGB")

        # Update mode: overwrite baseline and pass
        if do_update:
            self._baselines_dir.mkdir(parents=True, exist_ok=True)
            current.save(str(baseline_path))
            logger.info(f"visual_compare: baseline updated → {baseline_path}")
            return StepResult(step=step, status="passed",
                              output={"snapshot": snapshot_name, "mode": "updated"})

        # First run: no baseline yet — save and pass
        if not baseline_path.exists():
            self._baselines_dir.mkdir(parents=True, exist_ok=True)
            current.save(str(baseline_path))
            logger.info(f"visual_compare: baseline created → {baseline_path}")
            return StepResult(step=step, status="passed",
                              output={"snapshot": snapshot_name, "mode": "baseline_created"})

        # Compare against baseline
        baseline = Image.open(str(baseline_path)).convert("RGB")

        # Resize current to match baseline dimensions if they differ
        # (can happen after viewport changes)
        if current.size != baseline.size:
            current = current.resize(baseline.size, Image.LANCZOS)

        diff_image = ImageChops.difference(baseline, current)

        # Count pixels where any channel differs by more than 8/255 (noise floor).
        # Vectorised rather than a Python loop over getdata(): the same count,
        # ~7x faster on a full-page screenshot (0.34s -> 0.05s at 1280x800), and
        # getdata() is deprecated for removal in Pillow 14.
        diff_array = np.asarray(diff_image)
        height, width = diff_array.shape[0], diff_array.shape[1]
        total      = height * width
        changed    = int((diff_array.max(axis=2) > 8).sum())
        diff_ratio = changed / total

        if diff_ratio > threshold:
            # Amplify diff image so small differences are visible
            amplified = ImageEnhance.Brightness(diff_image).enhance(10)
            amplified.save(str(diff_path))
            msg = (
                f"Visual diff {diff_ratio:.2%} exceeds threshold {threshold:.2%} "
                f"for '{snapshot_name}'. Diff image → {diff_path}"
            )
            logger.warning(msg)
            return StepResult(
                step=step, status="failed", error=msg,
                screenshot=str(diff_path),
                output={"snapshot": snapshot_name, "diff_ratio": round(diff_ratio, 6),
                        "threshold": threshold, "diff_image": str(diff_path)},
            )

        logger.info(f"visual_compare: '{snapshot_name}' passed (diff={diff_ratio:.4%})")
        return StepResult(
            step=step, status="passed",
            output={"snapshot": snapshot_name, "diff_ratio": round(diff_ratio, 6),
                    "threshold": threshold},
        )


# ── assert_layout ─────────────────────────────────────────────────────────────

_PROBES_JS = Path(__file__).resolve().parent / "layout_probes.js"

#: The rules layout_probes.js can run, in its order. test_assert_layout.py keeps
#: this equal to the RULES array in the script, so a rule added on one side only
#: fails the build instead of being accepted by validate and refused in a browser.
LAYOUT_RULES = (
    "page-hscroll", "offscreen", "clipped-text", "box-overflow", "overlap",
    "heading-lines", "heading-uuid", "table-cell", "target-size", "dialog-fits",
    "nav-landmark", "nav-link-name", "phone-nav", "no-permanent-drawer-on-phone",
)

#: Rules that run only when `checks` names them, so a flow that names none keeps its result.
EXTRA_LAYOUT_RULES = ("row-heights", "covered-control", "cut-off-control", "controls-overlap")


def _probes_source() -> str:
    return _PROBES_JS.read_text(encoding="utf-8")


def _checks_rule(value) -> str | None:
    known = LAYOUT_RULES + EXTRA_LAYOUT_RULES
    unknown = [c for c in value if c not in known]
    if unknown:
        return f"unknown rule(s) {', '.join(map(repr, unknown))}; one of {', '.join(known)}"
    if not value:
        return "an empty list runs no rule, so the step could never fail; leave `checks` out to run the usual ones"
    return None


def _positive_rule(value) -> str | None:
    return None if value > 0 else "must be greater than 0"


def format_violations(violations: list[dict], viewport: dict | None = None) -> str:
    """One line per violation: rule, element, what is wrong. The step's error text."""
    size = f" at {viewport['width']}x{viewport['height']}" if viewport else ""
    lines = [f"assert_layout: {len(violations)} violation(s){size}"]
    for v in violations:
        text = f' "{v["text"]}"' if v.get("text") else ""
        r = v.get("rect") or {}
        where = (f" @ {r.get('x')},{r.get('y')} {r.get('width')}x{r.get('height')}"
                 if r else "")
        lines.append(f"  [{v['rule']}] {v['selector']}{text}{where} — {v['detail']}")
    return "\n".join(lines)


class AssertLayoutAction(ActionStrategy):
    """
    Fail the step when the page's layout is broken, measured in the page.

    Runs layout_probes.js against the live DOM and reports every violation, not
    the first: the element's selector, its text, its rect and what is wrong.
    It checks the DOM the page has *now*, so run it after the step that brings
    the page to the state you care about, and at the viewport you care about
    (`run --viewport 390x844@mobile`).

    Rules that run when `checks` is left out:

        page-hscroll      the page scrolls sideways
        offscreen         an element sticks out of the viewport and nothing clips it
        clipped-text      text is cut off by overflow with no title tooltip
        box-overflow      content spills out of a box that does not clip it
        overlap           siblings laid side by side intersect
        heading-lines     the h1 takes more than 3 lines
        heading-uuid      the h1 shows an id instead of a title
        table-cell        a cell is over 4 lines tall, or breaks a word mid-word
        target-size       an interactive target is smaller than `min_target` px
        dialog-fits       an open dialog or its buttons leave the viewport
        nav-landmark      no menu <nav>, not exactly one <main>, or several
                          <nav>s without a name each, or sharing one
        nav-link-name     a menu link has no accessible name
        phone-nav         below `phone_max` the menu shows before it is opened
        no-permanent-drawer-on-phone   a persistent side panel on a phone

    Rules that run only when `checks` names them:

        row-heights       boxed controls side by side differ in height
        covered-control   something lies over a control and would take its click;
                          only controls on the screen now, and the output's
                          `off_screen` counts the ones it could not judge
        cut-off-control   a container cuts a control off, or a button its icon
        controls-overlap  two controls overlap, `position: absolute` included

    `checks` replaces the usual list, so name every rule you want.

    It reads the DOM and never resolves an element, so the fuzzy cascade cannot
    make it pass by finding some other element. A page that cannot be measured
    (the probe script throws) fails the step: no answer is not a pass.
    """
    action_name = "assert_layout"
    params = (
        Param("checks", "text_list",
              rule=_checks_rule,
              rule_doc="be rule names from the list above — leave the key out to run the usual ones",
              doc="Which rules to run. Default: the first list above."),
        Param("ignore", "selector_list",
              doc="CSS selector or selectors; an element inside a match is not checked "
                  "(for example a third-party widget)."),
        Param("min_target", "number", default=24,
              rule=_positive_rule, rule_doc="be greater than 0",
              doc="Smallest interactive target, in CSS px (WCAG 2.5.8 says 24). A smaller "
                  "target still passes with clear space around it: a 24px circle on its "
                  "centre meeting no other target (at 24 or less), or a 24px target 8px "
                  "clear of the next (above 24). Use 40 for a phone tap-target policy."),
        Param("phone_max", "number", default=768,
              rule=_positive_rule, rule_doc="be greater than 0",
              doc="A viewport narrower than this is a phone: the phone-nav rules apply."),
    )
    example = {"action": "assert_layout", "description": "The list fits a phone",
               "extra": {"checks": ["page-hscroll", "clipped-text", "target-size"],
                         "min_target": 40}}
    domain      = "web"
    read_only   = True

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        extra = step.extra
        ignore = extra.get("ignore") or []
        opts = {
            "ignore": [ignore] if isinstance(ignore, str) else list(ignore),
            "minTarget": extra.get("min_target", 24),
            "phoneMax": extra.get("phone_max", 768),
        }
        checks = extra.get("checks")
        if checks is not None:
            if not isinstance(checks, list) or not checks:
                return StepResult(step=step, status="failed",
                                  error="assert_layout: extra.checks must be a non-empty list of rule names")
            problem = _checks_rule(checks)
            if problem:
                return StepResult(step=step, status="failed", error=f"assert_layout: extra.checks: {problem}")
            opts["checks"] = checks

        expr = f"() => {{ const probes = {_probes_source()}; return probes.run({json.dumps(opts)}); }}"
        try:
            report = await page.evaluate(expr)
        except Exception as exc:
            return StepResult(step=step, status="failed",
                              error=f"assert_layout: the layout probes could not run: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}")

        violations = report.get("violations", [])
        output = {"violations": violations, "rules": report.get("rules", []),
                  "viewport": report.get("viewport")}
        if report.get("offScreen") is not None:
            output["off_screen"] = report["offScreen"]
        if violations:
            return StepResult(step=step, status="failed", output=output,
                              error=format_violations(violations, report.get("viewport")))
        logger.info("assert_layout: %d rule(s), no violation", len(output["rules"]))
        return StepResult(step=step, status="passed", output=output)
