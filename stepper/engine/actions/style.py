"""
actions/style.py — hold a page to the project's own fonts, text sizes and spacing.

style_probes.js reads the computed styles from the page and groups them; this
module compares them with a rules file and names what differs. Code decides: the
same page gets the same answer, with no model and no network.

    {
      "fonts": ["Inter"],
      "text_sizes": [12, 14, 16, 20, 24, 32],
      "min_text_size": {"phone": 14, "desktop": 12},
      "spacing_step": 4,
      "min_side_margin": {"phone": 16, "tablet": 24, "desktop": 32},
      "control_heights": [36, 44]
    }

Every rule is optional, and any of them may be given per screen size.
"""

from __future__ import annotations

import difflib
import json
import logging
from pathlib import Path

from stepper.engine.actions._probes import reason, run_probe
from stepper.engine.actions.measurement import _data_root
from stepper.engine.interfaces import (
    ActionStrategy, StepConfig, StepResult, ExecutionContext,
)
from stepper.engine.params import Param

logger = logging.getLogger(__name__)

DEFAULT_RULES = "style_rules.json"

#: Rounding noise: `0.8rem` is 12.8px, and a zoomed layout can add a hair.
_TOLERANCE = 0.1 + 1e-6
#: A control as tall as its text lands on a fraction of a pixel.
_HEIGHT_TOLERANCE = 0.5

SIZES = ("phone", "tablet", "desktop")


def screen_size(width: float) -> str:
    """The name rules use for a screen this wide; the `--viewports` presets land on their own name."""
    return "phone" if width < 768 else "tablet" if width < 1024 else "desktop"


# ── the rules file ────────────────────────────────────────────────────────────

def _number(value) -> str | None:
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
    return None if ok else "must be a number greater than 0"


def _numbers(value) -> str | None:
    ok = isinstance(value, list) and value and not any(map(_number, value))
    return None if ok else "must be a list of numbers greater than 0"


def _names(value) -> str | None:
    ok = isinstance(value, list) and value and all(isinstance(v, str) and v.strip() for v in value)
    return None if ok else "must be a list of font names"


#: Each rule and what its value must be.
RULES = {
    "fonts": _names,
    "text_sizes": _numbers,
    "min_text_size": _number,
    "spacing_step": _number,
    "min_side_margin": _number,
    "control_heights": _numbers,
}


def check_rules(rules) -> str | None:
    """Why this is not a usable set of rules, or None."""
    if not isinstance(rules, dict) or not rules:
        return f"must be a JSON object with at least one of {', '.join(RULES)}"
    for name, value in rules.items():
        if name not in RULES:
            near = difflib.get_close_matches(name, RULES, n=1)
            return (f"unknown rule {name!r}; " +
                    (f"did you mean {near[0]!r}?" if near else f"one of {', '.join(RULES)}"))
        per_size = value if isinstance(value, dict) else {"": value}
        if not per_size:
            return f"{name} names no screen size"
        for size, one in per_size.items():
            if size and size not in SIZES:
                return f"{name}: unknown screen size {size!r}; one of {', '.join(SIZES)}"
            problem = RULES[name](one)
            if problem:
                return f"{name}{f'.{size}' if size else ''} {problem}"
    return None


def rules_for(rules: dict, size: str) -> dict:
    """The rules that apply at one screen size, with the per-size values picked."""
    picked = {name: value.get(size) if isinstance(value, dict) else value
              for name, value in rules.items()}
    return {name: value for name, value in picked.items() if value is not None}


# ── judging what the page uses ────────────────────────────────────────────────

def _px(value: float) -> str:
    return f"{value:g}px"


def _on_step(value: float, step: float) -> bool:
    return abs(value - round(value / step) * step) <= _TOLERANCE


def find_violations(rules: dict, seen: dict) -> list[dict]:
    """
    Every value on the page that breaks a rule, one entry per value rather than
    per element: 40 paragraphs at 13px are one decision, not 40.
    """
    out: list[dict] = []

    def add(rule: str, value, detail: str, groups: list[dict]) -> None:
        out.append({"rule": rule, "value": value, "detail": detail,
                    "count": sum(g["count"] for g in groups),
                    "examples": [e for g in groups for e in g["examples"]][:3]})

    def by(key: str) -> dict:
        grouped: dict = {}
        for g in seen["text"]:
            grouped.setdefault(g[key], []).append(g)
        return grouped

    if "fonts" in rules:
        allowed = {f.strip().lower() for f in rules["fonts"]}
        for font, groups in by("font").items():
            if font.lower() not in allowed:
                add("fonts", font, f"{font} is not one of {', '.join(rules['fonts'])}", groups)
    sizes, smallest = rules.get("text_sizes"), rules.get("min_text_size")
    for size, groups in sorted(by("size").items()):
        if smallest is not None and size < smallest - _TOLERANCE:
            add("min_text_size", size, f"{_px(size)} text is smaller than {_px(smallest)}", groups)
        elif sizes and not any(abs(size - s) <= _TOLERANCE for s in sizes):
            near = min(sizes, key=lambda s: abs(s - size))
            add("text_sizes", size, f"{_px(size)} text is not in the list; the nearest is {_px(near)}", groups)
    if "spacing_step" in rules:
        step = rules["spacing_step"]
        for g in seen["spacing"]:
            if not _on_step(g["value"], step):
                add("spacing_step", g["value"],
                    f"{g['property']} {_px(g['value'])} is not a multiple of {_px(step)}", [g])
    if "min_side_margin" in rules:
        least = rules["min_side_margin"]
        for side in ("left", "right"):
            close = [g for g in seen["edges"] if g["side"] == side and g["distance"] < least - _TOLERANCE]
            if close:
                nearest = min(g["distance"] for g in close)
                add("min_side_margin", nearest,
                    f"text is {_px(nearest)} from the {side} edge; the least allowed is {_px(least)}", close)
    if "control_heights" in rules:
        allowed_heights = rules["control_heights"]
        for g in seen["controls"]:
            if not any(abs(g["height"] - h) <= _HEIGHT_TOLERANCE for h in allowed_heights):
                add("control_heights", g["height"],
                    f"a {_px(g['height'])} tall control is not in the list; the nearest is "
                    f"{_px(min(allowed_heights, key=lambda h: abs(h - g['height'])))}", [g])
    return out


def format_style(violations: list[dict], size: str, viewport: dict) -> str:
    """One line per value that breaks a rule: what, how often, and where to look first."""
    lines = [f"assert_style: {len(violations)} violation(s) at {viewport['width']}x{viewport['height']} ({size})"]
    for v in violations:
        first = v["examples"][0]
        text = f' "{first["text"]}"' if first["text"] else ""
        more = f" and {v['count'] - 1} more" if v["count"] > 1 else ""
        lines.append(f"  [{v['rule']}] {v['detail']}: {first['selector']}{text}{more}")
    return "\n".join(lines)


# ── drafting a rules file ─────────────────────────────────────────────────────

def _drafted_step(spacing: list[dict]) -> int | None:
    """The largest usual step that at least four in five of the page's spacings follow."""
    total = sum(g["count"] for g in spacing)
    for step in (8, 4, 2):
        if total and sum(g["count"] for g in spacing if _on_step(g["value"], step)) >= 0.8 * total:
            return step
    return None


def draft_rules(seen: dict, size: str, earlier: dict | None = None) -> dict:
    """
    Rules this page already passes, apart from its rare odd spacings. `earlier`
    is the draft so far: pages and screen sizes add to it, so one flow run at
    three sizes drafts one file.
    """
    earlier = earlier or {}
    texts, draft = seen["text"], {}
    fonts = list(dict.fromkeys([*earlier.get("fonts", []), *(g["font"] for g in texts)]))
    text_sizes = sorted({*earlier.get("text_sizes", []), *(g["size"] for g in texts)})
    if fonts:
        draft["fonts"] = fonts
    if text_sizes:
        draft["text_sizes"] = [int(s) if s == int(s) else s for s in text_sizes]

    def least(name: str, value: float | None) -> None:
        kept = dict(earlier.get(name, {}))
        if value is not None and value >= 1:
            kept[size] = min(int(value), kept.get(size, int(value)))
        elif value is not None:
            kept.pop(size, None)
        if kept:
            draft[name] = {s: kept[s] for s in SIZES if s in kept}

    least("min_text_size", min((g["size"] for g in texts), default=None))
    step = _drafted_step(seen["spacing"] or [])
    # An earlier page with no usual step has already shown the pages share none.
    if step and (not earlier or "spacing_step" in earlier):
        draft["spacing_step"] = min(step, earlier.get("spacing_step", step))
    least("min_side_margin", min((g["distance"] for g in seen["edges"]), default=None))
    return draft


def usage(seen: dict) -> dict:
    """How many elements use each value, most used first: the short form a report keeps."""
    out: dict = {"fonts": {}, "text_sizes": {}, "spacing": {}}
    for g in seen["text"]:
        for kind, key in (("fonts", g["font"]), ("text_sizes", _px(g["size"]))):
            out[kind][key] = out[kind].get(key, 0) + g["count"]
    for g in seen["spacing"] or []:
        out["spacing"][f"{g['property']} {_px(g['value'])}"] = g["count"]
    out["control_heights"] = {_px(g["height"]): g["count"] for g in seen["controls"]}
    return {kind: dict(sorted(counts.items(), key=lambda kv: -kv[1])) for kind, counts in out.items()}


# ── the action ────────────────────────────────────────────────────────────────

def _never_fails(value) -> str | None:
    return "a step that suggests rules checks nothing and never fails" if value else None


class AssertStyleAction(ActionStrategy):
    """
    Fail the step when the page uses a font, text size or spacing your rules do not allow.

    The rules are a JSON file in the project, `style_rules.json` by default.
    Each rule is optional, and its value may be given per screen size, as
    {"phone": 14, "desktop": 12}. Below 768px wide is a phone, below 1024px a
    tablet, anything wider a desktop.

        fonts             the font families text may use
        text_sizes        the text sizes allowed, in px
        min_text_size     the smallest text allowed, in px
        spacing_step      margins, paddings and gaps are multiples of this, in px
        min_side_margin   the least space between text and the screen's sides, in px
        control_heights   the heights a button, field or select may have, in px

    No file yet? Run once with `suggest: true` to draft one from the page as it
    is. The draft goes to `style_rules.suggested.json`, never over your rules:
    delete what should not be there and rename it. More pages and screen sizes
    add to the same draft, so delete it to start again. The step's output counts
    how many elements use each value: a size used once is often a mistake.

    One entry is reported per value, with how many elements use it. `fonts`
    reads the first family the style asks for, which is not proof that the font
    loaded. A draft leaves `control_heights` out: `used` in the output lists
    the page's heights, and you choose. Only controls with a border or a
    background count; text areas, checkboxes and radios do not. `auto` and percentage spacing is not held to the step. Text inside
    an iframe, a shadow root or an svg is not checked.

    It never resolves an element, so the fuzzy cascade cannot make it pass by
    finding some other element. A page or a rules file that cannot be read, or
    no rule for this screen size, fails the step.
    """
    action_name = "assert_style"
    params = (
        Param("rules", "path", default=DEFAULT_RULES,
              doc="The rules file, relative to the project folder unless absolute."),
        Param("ignore", "selector_list",
              doc="CSS selector or selectors; what is inside a match is not checked "
                  "(for example a third-party widget)."),
        Param("suggest", "bool", default=False,
              rule=_never_fails, rule_severity="warning",
              rule_doc="be taken out once you have your rules",
              doc="Write a draft of the rules from this page instead of checking it."),
    )
    example = {"action": "assert_style", "description": "The page follows our style rules",
               "extra": {"rules": "style_rules.json"}}
    domain      = "web"
    read_only   = True

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        extra = step.extra

        def fail(why: str, output: dict | None = None) -> StepResult:
            return StepResult(step=step, status="failed", error=f"assert_style: {why}", output=output)

        path = Path(extra.get("rules") or DEFAULT_RULES)
        path = path if path.is_absolute() else _data_root() / path
        if path.suffix != ".json":
            return fail("extra.rules must name a .json file")
        suggest = bool(extra.get("suggest", False))
        source = path.with_suffix(".suggested.json") if suggest else path
        rules: dict = {}
        if source.exists() or not suggest:
            try:
                rules = json.loads(source.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return fail(f"no rules file at {path}; run the step once with \"suggest\": true to draft one")
            except (OSError, ValueError) as exc:
                return fail(f"{source} could not be read as JSON: {reason(exc)}")
            problem = check_rules(rules)
            if problem:
                return fail(f"{source.name}: {problem}")

        try:
            seen = await run_probe(page, "style_probes.js", extra.get("ignore"))
        except Exception as exc:
            return fail(f"the page could not be measured: {reason(exc)}")
        if not seen["text"]:
            return fail("the page shows no text, so nothing was checked")
        size = screen_size(seen["viewport"]["width"])
        output = {"screen_size": size, "viewport": seen["viewport"], "used": usage(seen)}

        if suggest:
            return self._suggest(step, source, draft_rules(seen, size, rules), output)

        active = rules_for(rules, size)
        if not active:
            return fail(f"{path.name} has no rule for a {size} screen, so nothing was checked", output)
        if "spacing_step" in active and seen["spacing"] is None:
            return fail("this browser cannot report spacing exactly; run the step in chromium", output)
        violations = find_violations(active, seen)
        output = {**output, "rules": active, "violations": violations}
        if violations:
            return StepResult(step=step, status="failed", output=output,
                              error=format_style(violations, size, seen["viewport"]))
        logger.info("assert_style: %s, no violation at %s", ", ".join(active), size)
        return StepResult(step=step, status="passed", output=output)

    @staticmethod
    def _suggest(step: StepConfig, target: Path, draft: dict, output: dict) -> StepResult:
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(draft, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except OSError as exc:
            return StepResult(step=step, status="failed",
                              error=f"assert_style: the draft could not be written: {reason(exc)}")
        logger.warning("assert_style: checked nothing; wrote a draft of the rules to %s", target)
        return StepResult(step=step, status="passed",
                          output={**output, "suggested": draft, "written_to": str(target)})
