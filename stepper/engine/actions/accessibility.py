"""
actions/accessibility.py — judge a page against WCAG with axe-core.

assert_accessible runs the vendored axe-core (vendor/axe-core/, MPL-2.0,
unmodified) inside the page and fails the step on every violation. Code decides:
the same page gets the same answer, with no network and no API key.

axe-core finds what a program can find. A pass means "no automatic failure",
not "accessible": what axe cannot decide comes back as `needs_review`.
"""

from __future__ import annotations

import asyncio
import difflib
import json
import logging
from functools import lru_cache
from pathlib import Path

from stepper.engine.actions.measurement import _positive_rule
from stepper.engine.interfaces import (
    ActionStrategy, StepConfig, StepResult, ExecutionContext,
)
from stepper.engine.params import Param

logger = logging.getLogger(__name__)

_AXE_JS = Path(__file__).resolve().parent / "vendor" / "axe-core" / "axe.min.js"

#: The vendored version; test_assert_accessible.py keeps it equal to the file's own.
AXE_VERSION = "4.14.1"

#: The WCAG tags each level adds. A level includes the ones before it.
_LEVEL_TAGS = {
    "A":   ("wcag2a", "wcag21a", "wcag22a"),
    "AA":  ("wcag2aa", "wcag21aa", "wcag22aa"),
    "AAA": ("wcag2aaa", "wcag21aaa", "wcag22aaa"),
}
LEVELS = tuple(_LEVEL_TAGS)

#: Rules about a whole page. A frame is checked by its own axe run, which would
#: otherwise ask an embedded widget for a page's title, language and skip link.
_PAGE_RULES = ("bypass", "document-title", "html-has-lang", "landmark-one-main",
               "page-has-heading-one", "region")


def level_tags(level: str) -> list[str]:
    """`AA` → every tag of A and AA, for WCAG 2.0, 2.1 and 2.2."""
    upto = LEVELS[:LEVELS.index(level) + 1]
    return [tag for name in upto for tag in _LEVEL_TAGS[name]]


def _no_empty_list(value) -> str | None:
    return None if value else "an empty list names no rule; leave the key out instead"


@lru_cache(maxsize=1)
def _axe_source() -> str:
    return _AXE_JS.read_text(encoding="utf-8")


def _expression(opts: dict) -> str:
    """
    One async function that runs axe and returns only what the report needs.

    axe is given undefined `define` / `module` so a page's own module loader
    does not swallow it, and the page's own `window.axe`, if any, is put back.
    An element's HTML is left out: it can carry form values into the report.
    """
    return """async () => {
  const opts = %s;
  const had = "axe" in window, previous = window.axe;
  (function (define, module, exports) {
%s
  }).call(window);
  const axe = window.axe;
  if (had) window.axe = previous; else delete window.axe;

  const known = new Set(axe.getRules().map(r => r.ruleId));
  const unknown = [...(opts.checks || []), ...opts.skip].filter(id => !known.has(id));
  if (unknown.length) return { unknown, known: [...known] };

  const rules = {};
  opts.skip.forEach(id => { rules[id] = { enabled: false }; });
  const context = { include: [["html"]] };
  if (opts.ignore.length) context.exclude = opts.ignore.map(s => [s]);
  const result = await axe.run(context, {
    iframes: false,
    resultTypes: ["violations", "incomplete"],
    runOnly: opts.checks ? { type: "rule", values: opts.checks.filter(id => !opts.skip.includes(id)) }
                         : { type: "tag", values: opts.tags },
    ...(opts.checks ? {} : { rules }),
  });
  const flat = groups => groups.flatMap(g => g.nodes.map(n => ({
    rule: g.id, impact: n.impact || g.impact || null, help: g.help, help_url: g.helpUrl,
    selector: n.target.map(t => Array.isArray(t) ? t.join(" >>> ") : t).join(" "),
    // Several `any` checks are alternatives ("add a label, or aria-label, or ..."): the
    // rule's own sentence says that shorter than all of them in a row.
    detail: [...n.all, ...n.none, ...(n.any.length === 1 ? n.any : [])]
      .map(c => c.message).filter(Boolean).join("; ") || g.help,
  })));
  return {
    violations: flat(result.violations), needs_review: flat(result.incomplete),
    rules_run: result.violations.length + result.incomplete.length
             + result.passes.length + result.inapplicable.length,
    viewport: { width: document.documentElement.clientWidth, height: window.innerHeight },
  };
}""" % (json.dumps(opts), _axe_source())


#: Whether a frame is part of what a person sees and was not named in `ignore`.
_FRAME_COUNTS_JS = """(el, ignore) => {
  if (ignore.some(s => el.closest(s))) return false;
  const r = el.getBoundingClientRect(), s = getComputedStyle(el);
  return r.width > 1 && r.height > 1 && s.visibility !== "hidden"
      && !el.closest('[aria-hidden="true"], [inert]');
}"""


def format_accessibility(violations: list[dict], viewport: dict | None = None) -> str:
    """One line per violation: rule, impact, element, what is wrong. The step's error text."""
    size = f" at {viewport['width']}x{viewport['height']}" if viewport else ""
    lines = [f"assert_accessible: {len(violations)} violation(s){size}"]
    for v in violations:
        frame = f" (in frame {v['frame']})" if v.get("frame") else ""
        impact = f" {v['impact']}" if v.get("impact") else ""
        lines.append(f"  [{v['rule']}]{impact}: {v['selector']}{frame} — {v['detail']} ({v['help_url']})")
    return "\n".join(lines)


def _reason(exc: BaseException) -> str:
    text = str(exc)
    return text.splitlines()[0] if text else type(exc).__name__


class AssertAccessibleAction(ActionStrategy):
    """
    Fail the step when the page breaks an accessibility rule a program can check.

    Runs axe-core in the page: color contrast, missing labels and alt text, bad
    ARIA, page language, tap-target size and more. Every violation is listed with
    its rule, impact, element, what is wrong and a link that explains the fix.
    Visible iframes are checked too, each on its own.

    It checks the page as it is *now*, so run it after the step that opens the
    dialog or menu you care about, and at the screen size you care about.

    A pass means no automatic failure, not that the page is accessible. What axe
    cannot decide (text over a photo, say) is listed in the step's output as
    `needs_review` and does not fail the step: a person has to look. Neither
    keyboard use nor what a screen reader says is covered.

    It never resolves an element, so the fuzzy cascade cannot make it pass by
    finding some other element. A page that cannot be checked fails the step.
    """
    action_name = "assert_accessible"
    params = (
        Param("level", "text", default="AA", enum=LEVELS, ignore_case=True,
              doc="The WCAG 2.2 level to hold the page to; AA includes A."),
        Param("checks", "text_list",
              rule=_no_empty_list, rule_doc="name at least one axe rule, or be left out",
              doc="Run only these axe rules, for example color-contrast, label, image-alt. "
                  "`level` is then not used. Default: every rule of the level."),
        Param("skip", "text_list",
              doc="axe rules to leave out, for example one you have accepted for now."),
        Param("ignore", "selector_list",
              doc="CSS selector or selectors; what is inside a match is not checked "
                  "(for example a third-party widget)."),
        Param("timeout_s", "number", default=30,
              rule=_positive_rule, rule_doc="be greater than 0",
              doc="Longest wait for the page, and for each iframe, to be checked."),
    )
    example = {"action": "assert_accessible", "description": "The page meets WCAG AA",
               "extra": {"level": "AA", "ignore": ".chat-widget"}}
    domain      = "web"
    read_only   = True

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        extra = step.extra

        def fail(why: str) -> StepResult:
            return StepResult(step=step, status="failed", error=f"assert_accessible: {why}")

        level = str(extra.get("level", "AA")).strip().upper()
        if level not in LEVELS:
            return fail(f"extra.level must be one of {', '.join(LEVELS)}, not {extra.get('level')!r}")
        checks, skip = extra.get("checks"), extra.get("skip") or []
        if checks is not None and (not isinstance(checks, list) or not checks):
            return fail("extra.checks must be a non-empty list of axe rule names")
        if not isinstance(skip, list):
            return fail("extra.skip must be a list of axe rule names")
        if checks is not None and not set(checks) - set(skip):
            return fail("extra.skip leaves out every rule in extra.checks, so the step could never fail")
        ignore = extra.get("ignore") or []
        ignore = [ignore] if isinstance(ignore, str) else list(ignore)
        timeout = extra.get("timeout_s", 30)
        opts = {"tags": level_tags(level), "checks": checks, "skip": skip, "ignore": ignore}

        try:
            report = await asyncio.wait_for(page.evaluate(_expression(opts)), timeout)
        except Exception as exc:
            return fail(f"the page could not be checked: {_reason(exc)}")
        if report.get("unknown"):
            hints = [m for u in report["unknown"] for m in difflib.get_close_matches(u, report["known"], n=1)]
            return fail(f"unknown axe rule(s) {', '.join(map(repr, report['unknown']))}"
                        + (f"; did you mean {', '.join(hints)}?" if hints else ""))
        if not report.get("rules_run"):
            return fail("no rule ran, so nothing was checked")

        violations, review = list(report["violations"]), list(report["needs_review"])
        await self._check_frames(page.main_frame, opts, timeout, violations, review)

        output = {"violations": violations, "needs_review": review,
                  "standard": None if checks else f"WCAG 2.2 {level}",
                  "rules_run": report["rules_run"], "viewport": report.get("viewport"),
                  "engine": f"axe-core {AXE_VERSION}"}
        if review:
            logger.warning("assert_accessible: %d item(s) axe cannot decide need a person: %s",
                           len(review), ", ".join(sorted({r["rule"] for r in review})))
        if violations:
            return StepResult(step=step, status="failed", output=output,
                              error=format_accessibility(violations, report.get("viewport")))
        logger.info("assert_accessible: %d rule(s), no violation", report["rules_run"])
        return StepResult(step=step, status="passed", output=output)

    async def _check_frames(self, parent, opts: dict, timeout: float,
                            violations: list, review: list) -> None:
        """
        Check each visible iframe under `parent`, then the ones inside it.

        A frame that cannot be checked is reported for review rather than
        dropped: it is often third-party and slow, so it does not fail the
        step, but a silent gap would read as a pass.
        """
        checks = opts["checks"]
        if checks is not None:
            checks = [c for c in checks if c not in _PAGE_RULES and c not in opts["skip"]]
            if not checks:
                return
        frame_opts = {**opts, "checks": checks,
                      "skip": [] if checks is not None else sorted({*opts["skip"], *_PAGE_RULES})}
        for frame in parent.child_frames:
            # Without the query: an embed URL often carries a token there.
            name = frame.url.split("?")[0] or frame.name or "iframe"
            try:
                element = await asyncio.wait_for(frame.frame_element(), timeout)
                if not await element.evaluate(_FRAME_COUNTS_JS, opts["ignore"]):
                    continue
                report = await asyncio.wait_for(frame.evaluate(_expression(frame_opts)), timeout)
            except Exception as exc:
                if frame.is_detached():
                    continue
                review.append({"rule": "frame-not-checked", "impact": None, "help": "Check this frame by hand",
                               "help_url": "", "selector": "iframe", "frame": name,
                               "detail": f"the frame could not be checked: {_reason(exc)}"})
                continue
            violations += [{**v, "frame": name} for v in report["violations"]]
            review += [{**v, "frame": name} for v in report["needs_review"]]
            await self._check_frames(frame, opts, timeout, violations, review)
