"""
actions/ai_look.py: does this page look and read like generic AI output?

ai_look_probes.js finds the visual signs and collects the page's text; this
module matches the stock wording, weighs the signs and adds them up. Code
decides: the same page gets the same score, with no model and no network.

The score is a judgment about looks. It says nothing about who made the page,
and a page can be right to use any one of these signs, so the step reports and
passes unless the flow sets its own limit.
"""

from __future__ import annotations

import logging
import re
from typing import NamedTuple

from stepper.engine.actions._probes import reason, run_probe
from stepper.engine.interfaces import (
    ActionStrategy, StepConfig, StepResult, ExecutionContext,
)
from stepper.engine.params import Param

logger = logging.getLogger(__name__)


class Sign(NamedTuple):
    what: str
    points: int
    least: int   # fewer than this is not a sign; it earns half the points
    many: int    # from here on it earns all of them


SIGNS = {
    "side_border": Sign("a coloured line on one side of a rounded box", 15, 1, 3),
    "gradient_text": Sign("text filled with a gradient", 15, 1, 2),
    "purple_gradient": Sign("a purple or indigo gradient", 15, 1, 3),
    "emoji_icons": Sign("an emoji used as an icon", 15, 3, 6),
    "icon_card_grid": Sign("a row of three or more cards, each an icon, a heading and a line", 10, 1, 2),
    "small_capital_labels": Sign("a tiny label in spaced-out capitals", 10, 3, 6),
    "glow": Sign("a coloured glow around a box", 10, 3, 6),
    "placeholder_text": Sign("placeholder text left in the page", 20, 1, 2),
    "stock_phrases": Sign("a stock marketing phrase", 20, 2, 5),
}

#: Wording that shows up on any product's page and says nothing about this one.
STOCK_PHRASES = [re.compile(p, re.IGNORECASE) for p in (
    r"\bunlock (?:the|your|new)\b",
    r"\b(?:unleash|harness) (?:the|your)\b",
    r"\belevate your\b",
    r"\bsupercharge\b",
    r"\bstreamline your\b",
    r"\bempower(?:s|ing)? (?:you|your|teams|businesses|creators)\b",
    r"\brevolutioni[sz](?:e|es|ing)\b",
    r"\btransform(?:s|ing)? the way (?:you|we|teams)\b",
    r"\bto the next level\b",
    r"\bseamless(?:ly)?\b",
    r"\beffortless(?:ly)?\b",
    r"\bcutting[- ]edge\b",
    r"\bstate[- ]of[- ]the[- ]art\b",
    r"\bgame[- ]chang(?:er|ing)\b",
    r"\bnext[- ]generation\b",
    r"\bin today['’]s (?:fast[- ]paced|digital|modern)\b",
    r"\bsay goodbye to\b",
    r"\bwhether you['’]re an? \b",
    r"\bnot just an? [^.!?]{2,40}[,;.:—–-]+ ?it['’]s\b",
    r"\btrusted by (?:thousands|millions|teams|leading|over|\d)",
    r"\bdelve\b",
)]

PLACEHOLDERS = [re.compile(p, re.IGNORECASE) for p in (
    r"\blorem ipsum\b",
    r"\b(?:john|jane) doe\b",
    r"\bacme (?:inc|corp|co)\b",
    r"\byour (?:company|tagline|headline|text|title) (?:name )?(?:goes )?here\b",
    r"\[(?:your|insert|company)[^\]]{0,40}\]",
)]


def _wording(blocks: list[dict], patterns: list[re.Pattern], distinct: bool) -> dict:
    """
    Where the patterns match. `distinct` counts each phrase once however often it
    is used: one favourite word is a habit, five different ones are the genre.
    """
    found = [{"selector": b["selector"], "text": m.group(0).strip(), "pattern": p.pattern}
             for b in blocks for p in patterns for m in [p.search(b["text"])] if m]
    if distinct:
        found = list({f["pattern"]: f for f in reversed(found)}.values())[::-1]
    return {"count": len(found), "examples": [{k: f[k] for k in ("selector", "text")} for f in found[:5]]}


def judge(seen: dict) -> tuple[int, list[dict]]:
    """The score, 0 to 100, and the signs behind it, heaviest first."""
    found = {**seen["signs"],
             "stock_phrases": _wording(seen["text"], STOCK_PHRASES, distinct=True),
             "placeholder_text": _wording(seen["text"], PLACEHOLDERS, distinct=False)}
    signs = []
    for name, sign in SIGNS.items():
        hit = found.get(name)
        if hit and hit["count"] >= sign.least:
            points = sign.points if hit["count"] >= sign.many else (sign.points + 1) // 2
            signs.append({"sign": name, "what": sign.what, "points": points, **hit})
    signs.sort(key=lambda s: -s["points"])
    return min(100, sum(s["points"] for s in signs)), signs


def level(score: int) -> str:
    return "few signs" if score < 25 else "some signs" if score < 50 else "many signs"


def format_ai_look(score: int, signs: list[dict]) -> str:
    """One line per sign: its points, what it is, how often, and where to look first."""
    lines = [f"check_ai_look: {score} of 100, {level(score)} of generic AI output"]
    for s in signs:
        first = s["examples"][0]
        text = f' "{first["text"]}"' if first["text"] else ""
        lines.append(f"  +{s['points']} [{s['sign']}] {s['what']}, {s['count']} found: {first['selector']}{text}")
    return "\n".join(lines)


def _score_rule(value) -> str | None:
    return None if 0 <= value <= 100 else "must be from 0 to 100"


class CheckAiLookAction(ActionStrategy):
    """
    Score how much the page looks and reads like generic AI output, with the reasons.

    The score is 0 to 100. It adds up signs that people read as machine-made:

        side_border           a coloured line on one side of a rounded box
        gradient_text         text filled with a gradient
        purple_gradient       purple or indigo gradients
        emoji_icons           three or more emoji used as icons
        icon_card_grid        a row of cards, each an icon, a heading and a line
        small_capital_labels  three or more tiny labels in spaced-out capitals
        glow                  three or more boxes with a coloured glow
        placeholder_text      "Lorem ipsum", "John Doe", "[your company]"
        stock_phrases         two or more different stock phrases, like "unlock the"

    A sign found once or twice earns half its points, and one found often earns
    all of them. Under 25 is few signs, under 50 some, and 50 or more many.

    The step passes whatever the score is, unless you set `max_score`. It is a
    judgment about looks, not proof of who made the page: read the reasons, and
    change what your design did not mean. Phrases are matched in English only.
    Text inside an iframe, a shadow root or an svg is not read.

    A page that cannot be read, or shows no text, fails the step.
    """
    action_name = "check_ai_look"
    params = (
        Param("max_score", "number", rule=_score_rule, rule_doc="be from 0 to 100",
              doc="Fail the step above this score. Without it, the step only reports."),
        Param("ignore", "selector_list",
              doc="CSS selector or selectors; what is inside a match is not checked "
                  "(for example text your users wrote)."),
    )
    example = {"action": "check_ai_look", "description": "The page does not look generic",
               "extra": {"max_score": 40}}
    domain      = "web"
    read_only   = True

    async def _execute(self, page, step: StepConfig, resolver,
                       context: ExecutionContext, behaviour=None) -> StepResult:
        extra = step.extra

        def fail(why: str) -> StepResult:
            return StepResult(step=step, status="failed", error=f"check_ai_look: {why}")

        limit = extra.get("max_score")
        if limit is not None and (isinstance(limit, bool) or not isinstance(limit, (int, float))
                                  or _score_rule(limit)):
            return fail("extra.max_score must be a number from 0 to 100")
        try:
            seen = await run_probe(page, "ai_look_probes.js", extra.get("ignore"))
        except Exception as exc:
            return fail(f"the page could not be read: {reason(exc)}")
        if not seen["text"]:
            return fail("the page shows no text, so nothing was checked")

        score, signs = judge(seen)
        output = {"score": score, "level": level(score), "signs": signs, "viewport": seen["viewport"]}
        report = format_ai_look(score, signs)
        if limit is not None and score > limit:
            return StepResult(step=step, status="failed", output=output,
                              error=f"{report}\n  the most this step allows is {limit:g}")
        logger.info(report)
        return StepResult(step=step, status="passed", output=output)
